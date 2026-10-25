//! Streaming decode of the Claude Code hook request.
//!
//! Tool inputs are untrusted and arbitrarily large. Known fields keep their
//! exact acceptance surface; the two range fields are classified without
//! retaining their original text or building a value tree.
//!
//! Classification observes the bytes handed to `serde_json` while a field is
//! consumed by `IgnoredAny`, so the parser still decides the whole value's
//! syntax. That ordering is an implementation property of the pinned
//! `serde_json` version, not a public trait guarantee: re-run the window
//! regression whenever the dependency is upgraded.

use std::cell::Cell;
use std::io::{self, BufReader, Read};
use std::rc::Rc;

use serde::de::{self, DeserializeSeed, IgnoredAny, MapAccess, SeqAccess, Visitor};
use serde::Deserialize;

/// Largest integer a JavaScript-style tool contract can express exactly.
pub const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

/// Outcome of reading one optional range field.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Field {
    Missing,
    Invalid,
    Valid(u64),
}

/// Fully decoded hook request.
#[derive(Debug)]
pub struct Request {
    pub tool_name: String,
    pub file_path: Option<String>,
    pub path: Option<String>,
    pub cwd: String,
    pub offset: Field,
    pub limit: Field,
}

#[derive(Clone, Copy, Default)]
struct Window {
    active: bool,
    mode: u8,
    value: u64,
}

impl Window {
    fn observe(&mut self, byte: u8) {
        if !self.active || self.mode == 3 {
            return;
        }
        match self.mode {
            0 if matches!(byte, b' ' | b'\n' | b'\r' | b'\t') => {}
            0 | 1 if byte.is_ascii_digit() => {
                self.mode = 1;
                match self
                    .value
                    .checked_mul(10)
                    .and_then(|value| value.checked_add((byte - b'0') as u64))
                {
                    Some(value) if value <= MAX_SAFE_INTEGER => self.value = value,
                    _ => self.mode = 3,
                }
            }
            1 if matches!(byte, b' ' | b'\n' | b'\r' | b'\t' | b',' | b'}' | b']') => self.mode = 2,
            _ => self.mode = 3,
        }
    }

    fn result(self) -> Field {
        if matches!(self.mode, 1 | 2) && self.value > 0 {
            Field::Valid(self.value)
        } else {
            Field::Invalid
        }
    }
}

type Shared = Rc<Cell<Window>>;

struct Observed<R> {
    reader: R,
    window: Shared,
}

impl<R: Read> Read for Observed<R> {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> {
        let count = self.reader.read(bytes)?;
        let mut window = self.window.get();
        if window.active {
            for byte in &bytes[..count] {
                window.observe(*byte);
            }
            self.window.set(window);
        }
        Ok(count)
    }
}

/// Closes the window on every exit path, including parse failures.
struct WindowGuard(Shared);

impl WindowGuard {
    fn open(window: Shared) -> Self {
        assert!(!window.get().active);
        window.set(Window {
            active: true,
            mode: 0,
            value: 0,
        });
        Self(window)
    }

    fn finish(self) -> Field {
        self.0.get().result()
    }
}

impl Drop for WindowGuard {
    fn drop(&mut self) {
        self.0.set(Window::default());
    }
}

struct RangeSeed(Shared);

impl<'de> DeserializeSeed<'de> for RangeSeed {
    type Value = Field;

    fn deserialize<D: de::Deserializer<'de>>(self, deserializer: D) -> Result<Field, D::Error> {
        // IgnoredAny owns syntax validation and full consumption; the window
        // result is adopted only after that succeeds.
        let guard = WindowGuard::open(self.0);
        IgnoredAny::deserialize(deserializer)?;
        Ok(guard.finish())
    }
}

#[derive(Deserialize)]
#[serde(field_identifier, rename_all = "snake_case")]
enum ToolKey {
    FilePath,
    Path,
    Offset,
    Limit,
    #[serde(other)]
    Other,
}

#[derive(Deserialize)]
#[serde(field_identifier, rename_all = "snake_case")]
enum RootKey {
    ToolName,
    ToolInput,
    Cwd,
    #[serde(other)]
    Other,
}

#[derive(Default)]
struct ToolParts {
    file_path: Option<String>,
    path: Option<String>,
    offset: Field,
    limit: Field,
}

impl Default for Field {
    fn default() -> Self {
        Self::Missing
    }
}

struct ToolSeed(Shared);

impl<'de> DeserializeSeed<'de> for ToolSeed {
    type Value = ToolParts;

    fn deserialize<D: de::Deserializer<'de>>(self, deserializer: D) -> Result<ToolParts, D::Error> {
        deserializer.deserialize_struct("ToolInput", &["file_path", "path"], ToolVisitor(self.0))
    }
}

struct ToolVisitor(Shared);

impl<'de> Visitor<'de> for ToolVisitor {
    type Value = ToolParts;

    fn expecting(&self, formatter: &mut std::fmt::Formatter) -> std::fmt::Result {
        formatter.write_str("struct ToolInput")
    }

    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<ToolParts, A::Error> {
        let mut file_path: Option<Option<String>> = None;
        let mut path: Option<Option<String>> = None;
        let mut offset = Field::Missing;
        let mut limit = Field::Missing;
        while let Some(key) = map.next_key::<ToolKey>()? {
            match key {
                ToolKey::FilePath => {
                    if file_path.is_some() {
                        return Err(de::Error::duplicate_field("file_path"));
                    }
                    file_path = Some(map.next_value()?);
                }
                ToolKey::Path => {
                    if path.is_some() {
                        return Err(de::Error::duplicate_field("path"));
                    }
                    path = Some(map.next_value()?);
                }
                // A repeated range key is unusable from then on, but every
                // repeated value is still consumed so the rest of the request
                // keeps its former meaning.
                ToolKey::Offset => {
                    if offset == Field::Missing {
                        offset = map.next_value_seed(RangeSeed(self.0.clone()))?;
                    } else {
                        let _: IgnoredAny = map.next_value()?;
                        offset = Field::Invalid;
                    }
                }
                ToolKey::Limit => {
                    if limit == Field::Missing {
                        limit = map.next_value_seed(RangeSeed(self.0.clone()))?;
                    } else {
                        let _: IgnoredAny = map.next_value()?;
                        limit = Field::Invalid;
                    }
                }
                ToolKey::Other => {
                    let _: IgnoredAny = map.next_value()?;
                }
            }
        }
        Ok(ToolParts {
            file_path: file_path.unwrap_or_default(),
            path: path.unwrap_or_default(),
            offset,
            limit,
        })
    }

    fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<ToolParts, A::Error> {
        let file_path = seq.next_element::<Option<String>>()?.unwrap_or_default();
        let path = seq.next_element::<Option<String>>()?.unwrap_or_default();
        if seq.next_element::<IgnoredAny>()?.is_some() {
            return Err(de::Error::invalid_length(3, &self));
        }
        Ok(ToolParts {
            file_path,
            path,
            ..ToolParts::default()
        })
    }
}

struct RootSeed(Shared);

impl<'de> DeserializeSeed<'de> for RootSeed {
    type Value = Request;

    fn deserialize<D: de::Deserializer<'de>>(self, deserializer: D) -> Result<Request, D::Error> {
        deserializer.deserialize_struct(
            "HookInput",
            &["tool_name", "tool_input", "cwd"],
            RootVisitor(self.0),
        )
    }
}

struct RootVisitor(Shared);

fn default_cwd() -> String {
    std::env::current_dir()
        .unwrap_or_default()
        .to_string_lossy()
        .into_owned()
}

impl<'de> Visitor<'de> for RootVisitor {
    type Value = Request;

    fn expecting(&self, formatter: &mut std::fmt::Formatter) -> std::fmt::Result {
        formatter.write_str("struct HookInput")
    }

    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Request, A::Error> {
        let mut tool_name: Option<String> = None;
        let mut input: Option<ToolParts> = None;
        let mut cwd: Option<String> = None;
        while let Some(key) = map.next_key::<RootKey>()? {
            match key {
                RootKey::ToolName => {
                    if tool_name.is_some() {
                        return Err(de::Error::duplicate_field("tool_name"));
                    }
                    tool_name = Some(map.next_value()?);
                }
                RootKey::ToolInput => {
                    if input.is_some() {
                        return Err(de::Error::duplicate_field("tool_input"));
                    }
                    input = Some(map.next_value_seed(ToolSeed(self.0.clone()))?);
                }
                RootKey::Cwd => {
                    if cwd.is_some() {
                        return Err(de::Error::duplicate_field("cwd"));
                    }
                    cwd = Some(map.next_value()?);
                }
                RootKey::Other => {
                    let _: IgnoredAny = map.next_value()?;
                }
            }
        }
        let input = input.unwrap_or_default();
        Ok(Request {
            tool_name: tool_name.unwrap_or_default(),
            file_path: input.file_path,
            path: input.path,
            cwd: cwd.unwrap_or_else(default_cwd),
            offset: input.offset,
            limit: input.limit,
        })
    }

    fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Request, A::Error> {
        let tool_name = seq.next_element::<String>()?.unwrap_or_default();
        let input = seq
            .next_element_seed(ToolSeed(self.0.clone()))?
            .unwrap_or_default();
        let cwd = seq.next_element::<String>()?.unwrap_or_else(default_cwd);
        if seq.next_element::<IgnoredAny>()?.is_some() {
            return Err(de::Error::invalid_length(4, &self));
        }
        Ok(Request {
            tool_name,
            file_path: input.file_path,
            path: input.path,
            cwd,
            offset: input.offset,
            limit: input.limit,
        })
    }
}

/// Decodes one request from `reader`, rejecting trailing content.
///
/// The buffer sits upstream of the observer so the window sees exactly the
/// bytes the parser consumes, and per-request state never outlives the call.
pub fn decode_reader<R: Read>(reader: R) -> Result<Request, serde_json::Error> {
    let window = Rc::new(Cell::new(Window::default()));
    let observed = Observed {
        reader: BufReader::new(reader),
        window: window.clone(),
    };
    let mut deserializer = serde_json::Deserializer::from_reader(observed);
    let result = RootSeed(window.clone()).deserialize(&mut deserializer);
    assert!(!window.get().active);
    let request = result?;
    deserializer.end()?;
    Ok(request)
}
