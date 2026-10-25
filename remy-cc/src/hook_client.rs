//! Claude Code hook clients speaking the daemon IPC protocol.

use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::env;
use std::fs;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Component, Path, PathBuf};
use std::process::ExitCode;
use std::time::Duration;

use rusqlite::{Connection, OpenFlags, OptionalExtension, Transaction, TransactionBehavior};
use serde_json::{json, Value};

use crate::protocol::{Request, Response, MAX_LINE_BYTES, PROTOCOL_VERSION};
use crate::state::{Job, JobPriority, JobStatus, STATE_SCHEMA_VERSION};

mod input;

use input::{Field, Request as HookInput};

// Windows scheduler-quantum floor (15.625 ms): connect needs >= 2 quanta.
// Read covers one round-trip plus the submit transaction's fsyncs
// (synchronous=FULL); 3 quanta proved insufficient under CI fsync spikes
// (M6 recurrence, run 87812349791), so read holds the pre-declared
// budget of 6 quanta.
const CONNECT_TIMEOUT: Duration = Duration::from_millis(35);
const READ_TIMEOUT: Duration = Duration::from_millis(100);
const CONFIG_SCHEMA_VERSION: &str = "1.0.0";
const SOURCE_EXTENSIONS: &[&str] = &[
    "py", "c", "h", "cpp", "hpp", "cc", "cxx", "hh", "hxx", "ts", "tsx", "rs",
];

#[derive(Debug, Clone, Copy)]
pub enum HookKind {
    Dirty,
    Enrich,
}

#[derive(Debug)]
struct HookConfig {
    db_path: PathBuf,
    tier_full_max: usize,
    tier_mid_max: usize,
    cap: usize,
    cap_large: usize,
    sig_max: usize,
}

#[derive(Debug)]
struct ClientError {
    kind: &'static str,
    detail: String,
}

impl ClientError {
    fn new(kind: &'static str, detail: impl Into<String>) -> Self {
        Self {
            kind,
            detail: detail.into(),
        }
    }
}

impl From<io::Error> for ClientError {
    fn from(error: io::Error) -> Self {
        Self::new("io", error.to_string())
    }
}

impl From<rusqlite::Error> for ClientError {
    fn from(error: rusqlite::Error) -> Self {
        Self::new("sqlite", error.to_string())
    }
}

struct IpcConnection {
    reader: BufReader<TcpStream>,
    writer: TcpStream,
    token: String,
}

pub fn run(kind: HookKind) -> ExitCode {
    let input = match input::decode_reader(io::stdin().lock()) {
        Ok(input) => input,
        Err(_) => return ExitCode::SUCCESS,
    };
    if !is_relevant(kind, &input) {
        return ExitCode::SUCCESS;
    }
    let output = match run_daemon_path(kind, &input) {
        Ok(output) => output,
        Err(error) => {
            emit_diagnostic(&error);
            None
        }
    };
    if let Some(output) = output {
        if let Ok(encoded) = serde_json::to_string(&output) {
            println!("{encoded}");
        }
    }
    ExitCode::SUCCESS
}

fn is_relevant(kind: HookKind, input: &HookInput) -> bool {
    match kind {
        HookKind::Dirty => matches!(input.tool_name.as_str(), "Edit" | "Write"),
        HookKind::Enrich => matches!(input.tool_name.as_str(), "Read" | "Glob" | "Grep"),
    }
}

fn requested_path(kind: HookKind, input: &HookInput) -> Option<&str> {
    match kind {
        HookKind::Dirty => input.file_path.as_deref(),
        HookKind::Enrich => input.file_path.as_deref().or(input.path.as_deref()),
    }
}

fn run_daemon_path(kind: HookKind, input: &HookInput) -> Result<Option<Value>, ClientError> {
    let Some(requested) = requested_path(kind, input) else {
        return Ok(None);
    };
    let root = fs::canonicalize(&input.cwd)
        .map_err(|error| ClientError::new("project_path", error.to_string()))?;
    let Some(file_path) = normalize_source_path(&root, requested) else {
        return Ok(None);
    };
    let config = HookConfig::load(&root)?;
    match kind {
        HookKind::Dirty => {
            let mut ipc = IpcConnection::connect()?;
            ipc.submit(&root, &config.db_path, &file_path, JobPriority::Background)?;
            Ok(None)
        }
        HookKind::Enrich => run_enrichment(&root, &file_path, &input, &config),
    }
}

impl HookConfig {
    fn load(root: &Path) -> Result<Self, ClientError> {
        let user_values = read_config_values(
            &crate::runtime::user_home()?
                .join(".claude")
                .join("remy-config.json"),
        );
        let project_values = read_config_values(&root.join(".claude").join("remy-config.json"));
        let db_raw = string_setting(
            "REMY_LOGIC_INDEX_DB_PATH",
            &project_values,
            &user_values,
            ".claude/logic_index.db",
        );
        let db_path = resolve_config_path(root, &db_raw);
        let mut config = Self {
            db_path,
            tier_full_max: int_setting(
                "REMY_ENRICHMENT_TIER_FULL_MAX",
                &project_values,
                &user_values,
                200,
                0,
                10_000,
            ),
            tier_mid_max: int_setting(
                "REMY_ENRICHMENT_TIER_MID_MAX",
                &project_values,
                &user_values,
                1_000,
                0,
                50_000,
            ),
            cap: int_setting(
                "REMY_ENRICHMENT_CAP",
                &project_values,
                &user_values,
                15,
                1,
                100,
            ),
            cap_large: int_setting(
                "REMY_ENRICHMENT_CAP_LARGE",
                &project_values,
                &user_values,
                10,
                1,
                100,
            ),
            sig_max: int_setting(
                "REMY_ENRICHMENT_SIG_MAX_CHARS",
                &project_values,
                &user_values,
                80,
                0,
                500,
            ),
        };
        if config.tier_full_max > config.tier_mid_max {
            config.tier_full_max = 200;
            config.tier_mid_max = 1_000;
        }
        if config.cap < config.cap_large {
            config.cap = 15;
            config.cap_large = 10;
        }
        Ok(config)
    }
}

fn read_config_values(path: &Path) -> HashMap<String, String> {
    let Ok(bytes) = fs::read(path) else {
        return HashMap::new();
    };
    let Ok(document) = serde_json::from_slice::<Value>(&bytes) else {
        return HashMap::new();
    };
    if document.get("schema_version").and_then(Value::as_str) != Some(CONFIG_SCHEMA_VERSION) {
        return HashMap::new();
    }
    document
        .get("values")
        .and_then(Value::as_object)
        .map(|values| {
            values
                .iter()
                .filter_map(|(key, value)| {
                    value.as_str().map(|value| (key.clone(), value.to_owned()))
                })
                .collect()
        })
        .unwrap_or_default()
}

fn setting_candidates<'a>(
    key: &str,
    project: &'a HashMap<String, String>,
    user: &'a HashMap<String, String>,
    default: &'a str,
) -> Vec<String> {
    let mut values = Vec::with_capacity(4);
    if let Ok(value) = env::var(key) {
        values.push(value);
    }
    if let Some(value) = project.get(key) {
        values.push(value.clone());
    }
    if let Some(value) = user.get(key) {
        values.push(value.clone());
    }
    values.push(default.to_owned());
    values
}

fn string_setting(
    key: &str,
    project: &HashMap<String, String>,
    user: &HashMap<String, String>,
    default: &str,
) -> String {
    setting_candidates(key, project, user, default)
        .into_iter()
        .find(|value| !value.is_empty())
        .unwrap_or_else(|| default.to_owned())
}

fn int_setting(
    key: &str,
    project: &HashMap<String, String>,
    user: &HashMap<String, String>,
    default: usize,
    minimum: usize,
    maximum: usize,
) -> usize {
    setting_candidates(key, project, user, &default.to_string())
        .into_iter()
        .filter_map(|value| value.trim().parse::<usize>().ok())
        .find(|value| *value >= minimum && *value <= maximum)
        .unwrap_or(default)
}

fn resolve_config_path(root: &Path, value: &str) -> PathBuf {
    let expanded = expand_tilde(value);
    let path = PathBuf::from(expanded);
    let candidate = if path.is_absolute() {
        path
    } else {
        root.join(path)
    };
    canonicalize_allow_missing(&candidate).unwrap_or(candidate)
}

fn expand_tilde(value: &str) -> String {
    if value == "~" {
        return crate::runtime::user_home()
            .unwrap_or_default()
            .to_string_lossy()
            .into_owned();
    }
    if let Some(rest) = value
        .strip_prefix("~/")
        .or_else(|| value.strip_prefix("~\\"))
    {
        if let Ok(home) = crate::runtime::user_home() {
            return home.join(rest).to_string_lossy().into_owned();
        }
    }
    value.to_owned()
}

fn normalize_source_path(root: &Path, file_path: &str) -> Option<String> {
    if file_path.is_empty() {
        return None;
    }
    let input = Path::new(file_path);
    let candidate = if input.is_absolute() {
        input.to_path_buf()
    } else {
        root.join(input)
    };
    let resolved = canonicalize_allow_missing(&candidate)?;
    let canonical_root = fs::canonicalize(root).ok()?;
    if resolved.is_dir() {
        return None;
    }
    let relative = resolved.strip_prefix(canonical_root).ok()?;
    let extension = relative.extension()?.to_string_lossy().to_ascii_lowercase();
    if !SOURCE_EXTENSIONS.contains(&extension.as_str()) {
        return None;
    }
    Some(relative.to_string_lossy().replace('\\', "/"))
}

fn canonicalize_allow_missing(path: &Path) -> Option<PathBuf> {
    if let Ok(resolved) = fs::canonicalize(path) {
        return Some(resolved);
    }
    let mut cursor = path;
    let mut missing = Vec::new();
    while !cursor.exists() {
        missing.push(cursor.file_name()?.to_os_string());
        cursor = cursor.parent()?;
    }
    let mut resolved = fs::canonicalize(cursor).ok()?;
    for component in missing.iter().rev() {
        resolved.push(component);
    }
    normalize_lexically(&resolved)
}

fn normalize_lexically(path: &Path) -> Option<PathBuf> {
    let mut result = PathBuf::new();
    for component in path.components() {
        match component {
            Component::Prefix(_) | Component::RootDir | Component::Normal(_) => {
                result.push(component)
            }
            Component::CurDir => {}
            Component::ParentDir => {
                if !result.pop() {
                    return None;
                }
            }
        }
    }
    Some(result)
}

impl IpcConnection {
    fn connect() -> Result<Self, ClientError> {
        let home = crate::remy_home().map_err(|message| ClientError::new("home", message))?;
        let run_dir = home.join("run");
        let port = crate::server::read_port(&run_dir)
            .ok_or_else(|| ClientError::new("endpoint", "daemon port is unavailable"))?;
        let token = crate::server::read_token(&run_dir)
            .ok_or_else(|| ClientError::new("endpoint", "daemon token is unavailable"))?;
        let address = SocketAddr::from(([127, 0, 0, 1], port));
        let stream = TcpStream::connect_timeout(&address, CONNECT_TIMEOUT)?;
        stream.set_read_timeout(Some(READ_TIMEOUT))?;
        stream.set_write_timeout(Some(READ_TIMEOUT))?;
        let _ = stream.set_nodelay(true);
        Ok(Self {
            reader: BufReader::new(stream.try_clone()?),
            writer: stream,
            token,
        })
    }

    fn request(&mut self, request: &Request) -> Result<Response, ClientError> {
        let encoded = serde_json::to_vec(request)
            .map_err(|error| ClientError::new("request_json", error.to_string()))?;
        self.writer.write_all(&encoded)?;
        self.writer.write_all(b"\n")?;
        self.writer.flush()?;
        let mut line = Vec::new();
        let read = (&mut self.reader)
            .take(MAX_LINE_BYTES + 1)
            .read_until(b'\n', &mut line)?;
        if read == 0 {
            return Err(ClientError::new("eof", "daemon closed without a response"));
        }
        if read as u64 > MAX_LINE_BYTES || !line.ends_with(b"\n") {
            return Err(ClientError::new(
                "response_size",
                "daemon response exceeds line limit",
            ));
        }
        serde_json::from_slice(&line)
            .map_err(|error| ClientError::new("response_json", error.to_string()))
    }

    fn submit(
        &mut self,
        project: &Path,
        db_path: &Path,
        file_path: &str,
        priority: JobPriority,
    ) -> Result<Job, ClientError> {
        let request = Request::SubmitJob {
            protocol_version: PROTOCOL_VERSION,
            state_schema_version: STATE_SCHEMA_VERSION,
            token: self.token.clone(),
            project_path: project.to_string_lossy().into_owned(),
            db_path: db_path.to_string_lossy().into_owned(),
            file_path: file_path.to_owned(),
            priority,
        };
        match self.request(&request)? {
            Response::Submitted { job, .. } => Ok(job),
            Response::Error { code, .. } => Err(ClientError::new("daemon_error", code)),
            _ => Err(ClientError::new(
                "response_type",
                "expected submitted response",
            )),
        }
    }

    fn latest_job(&mut self, project: &Path, file_path: &str) -> Result<Option<Job>, ClientError> {
        let request = Request::ListJobs {
            protocol_version: PROTOCOL_VERSION,
            state_schema_version: STATE_SCHEMA_VERSION,
            token: self.token.clone(),
            project_path: Some(project.to_string_lossy().into_owned()),
            file_path: Some(file_path.to_owned()),
            status: None,
            job_type: Some("incremental_scan".to_owned()),
            limit: Some(1),
        };
        match self.request(&request)? {
            Response::JobList { mut jobs, .. } => Ok(jobs.pop()),
            Response::Error { code, .. } => Err(ClientError::new("daemon_error", code)),
            _ => Err(ClientError::new(
                "response_type",
                "expected job_list response",
            )),
        }
    }

    fn promote(&mut self, job_id: i64) -> Result<Job, ClientError> {
        let request = Request::PromoteJob {
            protocol_version: PROTOCOL_VERSION,
            state_schema_version: STATE_SCHEMA_VERSION,
            token: self.token.clone(),
            job_id,
            priority: JobPriority::Interactive,
        };
        match self.request(&request)? {
            Response::Promoted { job, .. } => Ok(job),
            Response::Error { code, .. } => Err(ClientError::new("daemon_error", code)),
            _ => Err(ClientError::new(
                "response_type",
                "expected promoted response",
            )),
        }
    }
}

fn run_enrichment(
    root: &Path,
    target: &str,
    input: &HookInput,
    config: &HookConfig,
) -> Result<Option<Value>, ClientError> {
    let db = open_logic_db(&config.db_path)?;
    let mut targets = BTreeSet::from([target.to_owned()]);
    if let Some(connection) = db.as_ref() {
        for imported in load_imports(connection, target)? {
            if let Some(imported) = normalize_source_path(root, &imported) {
                targets.insert(imported);
            }
        }
    }

    // INV-R1: enrichment stays available without a running daemon; only the
    // freshness signal (which needs the job table over IPC) is skipped then.
    let mut freshness: BTreeMap<&'static str, Vec<String>> = BTreeMap::new();
    if let Ok(mut ipc) = IpcConnection::connect() {
        for file_path in &targets {
            let Some(job) = ipc.latest_job(root, file_path)? else {
                continue;
            };
            apply_job_state(&mut ipc, root, config, job, &mut freshness)?;
        }
    }

    let enrichment = db
        .as_ref()
        .map(|connection| build_enrichment(connection, target, config, declared_range(input)))
        .transpose()?
        .flatten();
    build_hook_output(enrichment, freshness)
}

/// Requested Read span that needs a decision.
///
/// `None` covers every request that keeps the file-level overview without
/// saying anything: non-Read tools, and a Read with no declared `limit`. Only a
/// declaration the tool actually made but that cannot be used earns a notice.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum DeclaredRange {
    /// A span was declared but is not a usable positive safe integer range.
    Invalid,
    /// A span was declared and can bound the symbol selection.
    Span { start: u64, end: u64 },
}

/// Interprets the declared offset/limit pair without touching the database.
///
/// Only an explicit, valid `limit` enables selection: a missing offset starts
/// at line 1, while an explicitly unusable offset does not silently become 1.
/// A missing `limit` is an ordinary file read, not a degraded declaration.
fn declared_range(input: &HookInput) -> Option<DeclaredRange> {
    if input.tool_name != "Read" {
        return None;
    }
    let limit = match input.limit {
        Field::Missing => return None,
        Field::Invalid => return Some(DeclaredRange::Invalid),
        Field::Valid(limit) => limit,
    };
    let start = match input.offset {
        Field::Missing => 1,
        Field::Invalid => return Some(DeclaredRange::Invalid),
        Field::Valid(start) => start,
    };
    match start
        .checked_add(limit - 1)
        .filter(|end| *end <= input::MAX_SAFE_INTEGER)
    {
        Some(end) => Some(DeclaredRange::Span { start, end }),
        None => Some(DeclaredRange::Invalid),
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum JobAction {
    None,
    Promote,
    Running,
    Retry,
}

fn job_action(status: JobStatus) -> JobAction {
    match status {
        JobStatus::Succeeded => JobAction::None,
        JobStatus::Pending => JobAction::Promote,
        JobStatus::Running => JobAction::Running,
        JobStatus::CancelRequested
        | JobStatus::Failed
        | JobStatus::Cancelled
        | JobStatus::Superseded => JobAction::Retry,
    }
}

fn apply_job_state(
    ipc: &mut IpcConnection,
    root: &Path,
    config: &HookConfig,
    job: Job,
    freshness: &mut BTreeMap<&'static str, Vec<String>>,
) -> Result<(), ClientError> {
    match job_action(job.status) {
        JobAction::None => {}
        JobAction::Promote => {
            let current = ipc.promote(job.id)?;
            match job_action(current.status) {
                JobAction::None => {}
                JobAction::Promote => push_freshness(freshness, "pending", &current.file_path),
                JobAction::Running => push_freshness(freshness, "running", &current.file_path),
                JobAction::Retry => {
                    ipc.submit(
                        root,
                        &config.db_path,
                        &current.file_path,
                        JobPriority::Interactive,
                    )?;
                    push_freshness(freshness, "retrying", &current.file_path);
                }
            }
        }
        JobAction::Running => push_freshness(freshness, "running", &job.file_path),
        JobAction::Retry => {
            ipc.submit(
                root,
                &config.db_path,
                &job.file_path,
                JobPriority::Interactive,
            )?;
            push_freshness(freshness, "retrying", &job.file_path);
        }
    }
    Ok(())
}

fn push_freshness(
    freshness: &mut BTreeMap<&'static str, Vec<String>>,
    status: &'static str,
    file_path: &str,
) {
    freshness
        .entry(status)
        .or_default()
        .push(file_path.to_owned());
}

fn open_logic_db(path: &Path) -> Result<Option<Connection>, ClientError> {
    if !path.exists() {
        return Ok(None);
    }
    Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)
        .map(Some)
        .map_err(ClientError::from)
}

fn load_imports(connection: &Connection, target: &str) -> Result<Vec<String>, ClientError> {
    let imports: Option<String> = connection
        .query_row(
            "SELECT imports FROM files WHERE path = ?1",
            [target],
            |row| row.get(0),
        )
        .optional()?;
    Ok(imports
        .as_deref()
        .and_then(|value| serde_json::from_str::<Vec<String>>(value).ok())
        .unwrap_or_default())
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum DetailLevel {
    Full,
    Mid,
    Minimal,
}

const CONTEXT_MAX_CHARS: usize = 4_000;
const CONTEXT_OPEN: &str = "<logic_context>\n";
const CONTEXT_CLOSE: &str = "\n</logic_context>";
const CONTEXT_SCOPE: &str =
    "Scope: file-level indexed relationships; index evidence is not source/runtime verification.";
const CONTEXT_SCOPE_SPAN: &str =
    "Scope: selected-symbol indexed relationships; index evidence is not source/runtime verification.";

struct Enrichment {
    header: String,
    selection: SelectionNote,
    directions: Vec<EnrichmentDirection>,
}

/// How the displayed neighbors were selected, and why.
enum SelectionNote {
    /// File-level overview without any declared span.
    FileScope,
    /// A span was declared but selection fell back to the whole file.
    Degraded(&'static str),
    /// Names overlapping the declared span, of which `total` were accepted.
    Span { names: Vec<String>, total: usize },
}

struct EnrichmentDirection {
    label: &'static str,
    scope: String,
    entries: Vec<EnrichmentEntry>,
    cap_truncated: bool,
    // 导入列表按既有回退契约完整读取，仅限制展示。
    omitted_imports: Option<usize>,
}

struct EnrichmentEntry {
    text: String,
    evidence: Vec<&'static str>,
    via: Vec<String>,
    via_truncated: bool,
}

#[derive(Clone, Copy)]
enum Direction {
    Outgoing,
    Incoming,
}

/// Wide the relation queries look: the whole file, or only the selected names.
#[derive(Clone, Copy)]
enum RelationScope<'a> {
    /// The whole target file.
    File { target: &'a str },
    /// The accepted symbol names and the file they belong to.
    Span {
        target: &'a str,
        names: &'a [String],
    },
}

/// SQL predicate plus its bound parameters for one direction.
///
/// The neighbor query, the provenance query and the `via` query all take their
/// filter from here, so a span-limited neighbor list can never borrow evidence
/// that belongs to an unselected edge.
struct RelationFilter {
    neighbor: &'static str,
    scope: &'static str,
    condition: String,
    params: Vec<String>,
}

impl RelationScope<'_> {
    fn filter(self, direction: Direction) -> RelationFilter {
        let neighbor = direction.neighbor();
        match (self, direction) {
            (Self::File { target }, _) => RelationFilter {
                neighbor,
                scope: "file-level",
                condition: direction.file_condition().to_owned(),
                params: vec![direction.file_param(target)],
            },
            (Self::Span { target, names }, Direction::Outgoing) => RelationFilter {
                neighbor,
                scope: "selected-symbol",
                condition: format!(
                    "source_file = ?1 AND callee_qualified IS NOT NULL AND caller IN ({})",
                    placeholders(2, names.len())
                ),
                params: std::iter::once(target.to_owned())
                    .chain(names.iter().cloned())
                    .collect(),
            },
            (Self::Span { target, names }, Direction::Incoming) => RelationFilter {
                neighbor,
                scope: "selected-symbol",
                condition: format!("callee_qualified IN ({})", placeholders(1, names.len())),
                params: names
                    .iter()
                    .map(|name| format!("{target}::{name}"))
                    .collect(),
            },
        }
    }
}

/// `?start..?start+count-1`, the placeholders for a bound `IN` list.
fn placeholders(start: usize, count: usize) -> String {
    (start..start + count)
        .map(|index| format!("?{index}"))
        .collect::<Vec<_>>()
        .join(",")
}

/// `?n` for a single bound value following `used` earlier parameters.
fn next_placeholder(used: usize) -> String {
    format!("?{}", used + 1)
}

impl Direction {
    fn neighbor(self) -> &'static str {
        match self {
            Self::Outgoing => "callee_qualified",
            Self::Incoming => "source_file || '::' || caller",
        }
    }

    /// File-level predicate; the bound value is `target` (or `target::%`).
    ///
    /// Unresolved calls store `callee_qualified` as NULL and are not neighbors,
    /// so the outgoing predicate must exclude them or reading the column as
    /// text fails the whole request.
    fn file_condition(self) -> &'static str {
        match self {
            Self::Outgoing => "source_file = ?1 AND callee_qualified IS NOT NULL",
            Self::Incoming => "callee_qualified LIKE ?1",
        }
    }

    fn file_param(self, target: &str) -> String {
        match self {
            Self::Outgoing => target.to_owned(),
            Self::Incoming => format!("{target}::%"),
        }
    }
}

fn build_enrichment(
    connection: &Connection,
    target: &str,
    config: &HookConfig,
    declared: Option<DeclaredRange>,
) -> Result<Option<Enrichment>, ClientError> {
    // 正文快照不跨作业协调；渲染和工具执行前释放，错误路径由事务析构释放。
    let snapshot = Transaction::new_unchecked(connection, TransactionBehavior::Deferred)?;
    let enrichment = collect_enrichment(&snapshot, target, config, declared)?;
    snapshot.rollback()?;
    Ok(enrichment)
}

/// Upper bound on overlapping symbol names accepted for one declared span.
///
/// This is an internal resource guard, not a measured optimum and not the
/// neighbor display cap: exceeding it degrades the whole file rather than
/// claiming a complete selection from a truncated anchor list.
const SPAN_ANCHOR_LIMIT: usize = 32;

/// Symbol names overlapping the declared span, or the reason selection is not
/// trustworthy enough to replace the file-level overview.
enum SpanSelection {
    Names {
        names: Vec<String>,
        /// True when more names overlapped than the accepted list contains.
        overflow: bool,
    },
    Degraded(&'static str),
}

fn span_selection(
    connection: &Connection,
    target: &str,
    span: (u64, u64),
) -> Result<SpanSelection, ClientError> {
    // Selection is an enhancement over the file-level overview, so any reason
    // it cannot be trusted — including a database that predates these tables —
    // degrades the file instead of failing the whole request. That keeps the
    // "declared range only narrows" promise reachable on older indexes.
    match select_by_span(connection, target, span) {
        Ok(selection) => Ok(selection),
        Err(error) if is_missing_schema(&error) => {
            Ok(SpanSelection::Degraded("index lacks span data"))
        }
        Err(error) => Err(error),
    }
}

/// A missing table or column means the index cannot answer span questions yet.
fn is_missing_schema(error: &ClientError) -> bool {
    error.kind == "sqlite" && error.detail.contains("no such table")
}

fn select_by_span(
    connection: &Connection,
    target: &str,
    span: (u64, u64),
) -> Result<SpanSelection, ClientError> {
    // An unusable span anywhere in the file cannot be ruled out of the read,
    // so it blocks selection for the whole file.
    let bad_span: bool = connection.query_row(
        "SELECT EXISTS (SELECT 1 FROM symbols WHERE file_path = ?1 AND (\
                lineno IS NULL OR end_lineno IS NULL OR lineno < 1 OR end_lineno < lineno)) \
             OR EXISTS (SELECT 1 FROM symbol_occurrences WHERE file_path = ?1 AND (\
                lineno IS NULL OR end_lineno IS NULL OR lineno < 1 OR end_lineno < lineno))",
        [target],
        |row| row.get(0),
    )?;
    if bad_span {
        return Ok(SpanSelection::Degraded("index span unknown"));
    }
    // Any conflicted definition in the file blocks narrowing: the plan asks for
    // the conflict check before names are chosen, so a conflicted name outside
    // the read window still makes the file-level answer the trustworthy one.
    let conflicted: bool = connection.query_row(
        "SELECT EXISTS (SELECT 1 FROM symbol_occurrences WHERE file_path = ?1)",
        [target],
        |row| row.get(0),
    )?;
    if conflicted {
        return Ok(SpanSelection::Degraded("conflicting symbol definition"));
    }
    let (start, end) = (span.0 as i64, span.1 as i64);
    let limit = (SPAN_ANCHOR_LIMIT + 1) as i64;
    let mut statement = connection.prepare(
        "SELECT name FROM (\
             SELECT name FROM symbols WHERE file_path = ?1 \
               AND lineno <= ?3 AND end_lineno >= ?2 \
             UNION \
             SELECT name FROM symbol_occurrences WHERE file_path = ?1 \
               AND lineno <= ?3 AND end_lineno >= ?2) \
         ORDER BY name COLLATE BINARY LIMIT ?4",
    )?;
    let names = statement
        .query_map((target, start, end, limit), |row| row.get::<_, String>(0))?
        .collect::<Result<Vec<_>, _>>()?;
    if names.is_empty() {
        return Ok(SpanSelection::Degraded("no overlapping symbol"));
    }
    // An edge whose caller matches no symbol has no defensible owner inside
    // the file, so the file-level relation set cannot be narrowed either.
    let unattributed: bool = connection.query_row(
        "SELECT EXISTS (SELECT 1 FROM edges e WHERE e.source_file = ?1 \
             AND e.callee_qualified IS NOT NULL \
             AND NOT EXISTS (SELECT 1 FROM symbols s \
                   WHERE s.file_path = e.source_file AND s.name = e.caller))",
        [target],
        |row| row.get(0),
    )?;
    if unattributed {
        return Ok(SpanSelection::Degraded("unattributed caller"));
    }
    let overflow = names.len() > SPAN_ANCHOR_LIMIT;
    let mut names = names;
    names.truncate(SPAN_ANCHOR_LIMIT);
    Ok(SpanSelection::Names { names, overflow })
}

fn collect_enrichment(
    connection: &Connection,
    target: &str,
    config: &HookConfig,
    declared: Option<DeclaredRange>,
) -> Result<Option<Enrichment>, ClientError> {
    let file_row: Option<(Option<String>, Option<String>)> = connection
        .query_row(
            "SELECT layer, imports FROM files WHERE path = ?1",
            [target],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .optional()?;
    let Some((layer, imports_json)) = file_row else {
        return Ok(None);
    };
    let file_count: i64 =
        connection.query_row("SELECT COUNT(*) FROM files", [], |row| row.get(0))?;
    let (cap, detail) = if file_count > config.tier_mid_max as i64 {
        (config.cap_large, DetailLevel::Minimal)
    } else if file_count > config.tier_full_max as i64 {
        (config.cap, DetailLevel::Mid)
    } else {
        (config.cap, DetailLevel::Full)
    };
    let header = match layer {
        Some(layer) if !layer.is_empty() => {
            format!(
                "[Logic Context] {} ({})",
                display_text(target),
                display_text(&layer)
            )
        }
        _ => format!("[Logic Context] {}", display_text(target)),
    };

    // Selection happens before the cap so a necessary symbol cannot be pushed
    // out by unrelated, alphabetically earlier neighbors.
    let note = match declared {
        None => SelectionNote::FileScope,
        Some(DeclaredRange::Invalid) => SelectionNote::Degraded("declared range unusable"),
        Some(DeclaredRange::Span { start, end }) => {
            match span_selection(connection, target, (start, end))? {
                SpanSelection::Degraded(reason) => SelectionNote::Degraded(reason),
                SpanSelection::Names { overflow: true, .. } => {
                    SelectionNote::Degraded("too many overlapping symbols")
                }
                SpanSelection::Names {
                    names,
                    overflow: false,
                } => {
                    if names.is_empty() {
                        SelectionNote::Degraded("no overlapping symbol")
                    } else {
                        SelectionNote::Span {
                            total: names.len(),
                            names,
                        }
                    }
                }
            }
        }
    };

    // The import fallback answers to the raw file-level relations, never to
    // what span selection happened to leave behind.
    let file_has_relations: bool = connection.query_row(
        "SELECT EXISTS (SELECT 1 FROM edges WHERE source_file = ?1 AND callee_qualified IS NOT NULL) \
             OR EXISTS (SELECT 1 FROM edges WHERE callee_qualified LIKE ?2)",
        (target, format!("{target}::%")),
        |row| row.get(0),
    )?;

    let selected = match &note {
        SelectionNote::Span { names, .. } => Some(names.as_slice()),
        _ => None,
    };
    let scope = match selected {
        Some(names) => RelationScope::Span { target, names },
        None => RelationScope::File { target },
    };

    let mut directions = Vec::with_capacity(2);
    for (direction, label) in [
        (Direction::Outgoing, "Calls into:"),
        (Direction::Incoming, "Called by:"),
    ] {
        let filter = scope.filter(direction);
        let neighbors = collect_neighbors(connection, &filter, cap)?;
        let mut direction_scope = filter.scope.to_owned();
        direction_scope.push(' ');
        direction_scope.push_str(match direction {
            Direction::Outgoing => "outgoing",
            Direction::Incoming => "incoming",
        });
        directions.push(EnrichmentDirection {
            label,
            scope: direction_scope,
            entries: collect_entries(
                connection,
                &filter,
                &neighbors.names,
                detail,
                config.sig_max,
            )?,
            cap_truncated: neighbors.truncated,
            omitted_imports: None,
        });
    }

    // A declared span with no resolved neighborhood keeps its own explanation;
    // only a file with no relations at all may fall back to imports. The span
    // note stays even then, so the reader can tell both facts apart.
    if !file_has_relations {
        let imports = imports_json
            .as_deref()
            .and_then(|value| serde_json::from_str::<Vec<String>>(value).ok())
            .unwrap_or_default();
        if imports.is_empty() {
            return Ok(None);
        }
        let omitted = imports.len().saturating_sub(cap);
        directions.push(EnrichmentDirection {
            label: "Imports:",
            scope: "file-level import fallback".to_owned(),
            entries: imports
                .into_iter()
                .take(cap)
                .map(|value| EnrichmentEntry {
                    text: display_text(&value),
                    evidence: Vec::new(),
                    via: Vec::new(),
                    via_truncated: false,
                })
                .collect(),
            cap_truncated: omitted != 0,
            omitted_imports: Some(omitted),
        });
    }
    Ok(Some(Enrichment {
        header,
        selection: note,
        directions,
    }))
}

struct Neighbors {
    names: Vec<String>,
    truncated: bool,
}

fn collect_neighbors(
    connection: &Connection,
    filter: &RelationFilter,
    cap: usize,
) -> Result<Neighbors, ClientError> {
    let limit_placeholder = next_placeholder(filter.params.len());
    let mut statement = connection.prepare(&format!(
        "SELECT DISTINCT {} COLLATE BINARY FROM edges \
         WHERE {} ORDER BY {} COLLATE BINARY LIMIT {limit_placeholder}",
        filter.neighbor, filter.condition, filter.neighbor
    ))?;
    let mut parameters = filter.params.clone();
    parameters.push((cap + 1).to_string());
    let mut names = statement
        .query_map(rusqlite::params_from_iter(parameters.iter()), |row| {
            row.get::<_, String>(0)
        })?
        .collect::<Result<Vec<_>, _>>()?;
    let truncated = names.len() > cap;
    names.truncate(cap);
    Ok(Neighbors { names, truncated })
}

fn collect_entries(
    connection: &Connection,
    filter: &RelationFilter,
    qualified_names: &[String],
    detail: DetailLevel,
    sig_max: usize,
) -> Result<Vec<EnrichmentEntry>, ClientError> {
    if qualified_names.is_empty() {
        return Ok(Vec::new());
    }
    let neighbor = filter.neighbor;
    // The neighbor list narrows the same relation the filter already selected,
    // so categories and `via` come only from edges the span actually owns.
    let placeholders = placeholders(filter.params.len() + 1, qualified_names.len());
    let selection = format!(
        "({}) AND ({neighbor}) IN ({placeholders})",
        filter.condition
    );
    let parameters: Vec<_> = filter
        .params
        .iter()
        .cloned()
        .chain(qualified_names.iter().cloned())
        .collect();
    // 每个候选最多六类证据；批量选择避免对高扇出文件逐邻居重复扫描。
    let mut statement = connection.prepare(&format!(
        "SELECT DISTINCT ({neighbor}) COLLATE BINARY, \
         CASE WHEN provenance IN ('definite','probable','speculative','inferred') THEN provenance \
              WHEN provenance IS NULL OR provenance = '' THEN 'missing' ELSE 'unknown' END \
         FROM edges WHERE {selection}"
    ))?;
    let mut categories: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    for row in statement.query_map(rusqlite::params_from_iter(parameters.iter()), |row| {
        Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
    })? {
        let (qualified, category) = row?;
        categories.entry(qualified).or_default().insert(category);
    }
    // SQLite文本长度在NUL处结束，先限制UTF-8字节，再核对完整标量字符数。
    let max_via_bytes = CONTEXT_MAX_CHARS * 4;
    let mut statement = connection.prepare(&format!(
        "WITH candidates AS (\
             SELECT DISTINCT ({neighbor}) COLLATE BINARY AS neighbor, via COLLATE BINARY AS via \
             FROM edges WHERE {selection} AND via IS NOT NULL AND via <> ''\
         ), ranked AS (\
             SELECT neighbor, via, ROW_NUMBER() OVER \
             (PARTITION BY neighbor ORDER BY via COLLATE BINARY) AS example_rank FROM candidates\
         ) SELECT neighbor, CASE WHEN length(via) <= {CONTEXT_MAX_CHARS} \
           AND length(CAST(via AS BLOB)) <= {max_via_bytes} THEN via ELSE NULL END \
           FROM ranked WHERE example_rank <= 3 ORDER BY neighbor COLLATE BINARY, example_rank"
    ))?;
    let mut examples: BTreeMap<String, Vec<Option<String>>> = BTreeMap::new();
    for row in statement.query_map(rusqlite::params_from_iter(parameters.iter()), |row| {
        Ok((row.get::<_, String>(0)?, row.get::<_, Option<String>>(1)?))
    })? {
        let (qualified, via) = row?;
        examples.entry(qualified).or_default().push(via);
    }
    let mut entries = Vec::with_capacity(qualified_names.len());
    for qualified in qualified_names {
        let labels = categories.remove(qualified).unwrap_or_default();
        let evidence = [
            "definite",
            "probable",
            "speculative",
            "inferred",
            "missing",
            "unknown",
        ]
        .into_iter()
        .filter(|label| labels.contains(*label))
        .collect();
        let candidate_vias = examples.remove(qualified).unwrap_or_default();
        let mut via_truncated = candidate_vias.len() > 2;
        let mut via = Vec::new();
        for example in candidate_vias.into_iter().take(2) {
            match example {
                Some(example) if example.chars().count() <= CONTEXT_MAX_CHARS => {
                    via.push(display_text(&example));
                }
                _ => via_truncated = true,
            }
        }
        let text = format_groups(connection, std::slice::from_ref(qualified), detail, sig_max)?
            .into_iter()
            .next()
            .unwrap_or_default();
        entries.push(EnrichmentEntry {
            text: display_text(&text),
            evidence,
            via,
            via_truncated,
        });
    }
    Ok(entries)
}

fn display_text(value: &str) -> String {
    let mut output = String::new();
    for character in value.chars() {
        match character {
            '&' => output.push_str("&amp;"),
            '<' => output.push_str("&lt;"),
            '>' => output.push_str("&gt;"),
            '\n' => output.push_str("\\n"),
            '\r' => output.push_str("\\r"),
            '\t' => output.push_str("\\t"),
            character if character.is_control() => {
                output.push_str(&format!("\\u{{{:x}}}", character as u32));
            }
            character => output.push(character),
        }
    }
    output
}

fn format_groups(
    connection: &Connection,
    qualified_names: &[String],
    detail: DetailLevel,
    sig_max: usize,
) -> Result<Vec<String>, ClientError> {
    let mut groups: Vec<(String, Option<String>, Vec<String>)> = Vec::new();
    for qualified in qualified_names {
        let (file_path, entry, layer) = symbol_detail(connection, qualified, detail, sig_max)?;
        let key = file_path.unwrap_or_else(|| "?".to_owned());
        if let Some((_, _, entries)) = groups.iter_mut().find(|(path, _, _)| path == &key) {
            entries.push(entry);
        } else {
            groups.push((key, layer, vec![entry]));
        }
    }
    Ok(groups
        .into_iter()
        .map(|(file_path, layer, entries)| {
            let layer = layer.map(|value| format!(" ({value})")).unwrap_or_default();
            if entries.len() == 1 {
                format!("{file_path}{layer}::{}", entries[0])
            } else {
                format!("{file_path}{layer}::{{{}}}", entries.join(", "))
            }
        })
        .collect())
}

type SymbolRow = (Option<i64>, Option<i64>, Option<String>, Option<String>);

fn symbol_detail(
    connection: &Connection,
    qualified: &str,
    detail: DetailLevel,
    sig_max: usize,
) -> Result<(Option<String>, String, Option<String>), ClientError> {
    let Some((file_path, name)) = qualified.split_once("::") else {
        return Ok((None, qualified.to_owned(), None));
    };
    let row: Option<SymbolRow> = connection
        .query_row(
            "SELECT lineno, end_lineno, args, layer FROM symbols s \
             JOIN files f ON s.file_path = f.path \
             WHERE s.file_path = ?1 AND s.name = ?2",
            (file_path, name),
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
        )
        .optional()?;
    let Some((line, end_line, args, layer)) = row else {
        return Ok((Some(file_path.to_owned()), name.to_owned(), None));
    };
    let range = match (line, end_line) {
        (Some(line), Some(end_line)) => format!(" [L{line}-L{end_line}]"),
        (Some(line), None) => format!(" [L{line}]"),
        _ => String::new(),
    };
    let entry = match detail {
        DetailLevel::Full => {
            let signature = args
                .as_deref()
                .map(|value| format_signature(value, sig_max))
                .unwrap_or_default();
            if signature.is_empty() {
                format!("{name}{range}")
            } else {
                format!("{name}{range} | {signature}")
            }
        }
        DetailLevel::Mid => format!("{name}{range}"),
        DetailLevel::Minimal => name.to_owned(),
    };
    Ok((Some(file_path.to_owned()), entry, layer))
}

fn format_signature(value: &str, maximum: usize) -> String {
    if value.is_empty() || maximum == 0 {
        return String::new();
    }
    if value.chars().count() <= maximum {
        return value.to_owned();
    }
    let prefix: String = value.chars().take(maximum).collect();
    let count = value.matches(',').count() + 1;
    format!("{prefix}... ({count} args)")
}

impl EnrichmentEntry {
    fn render(&self, budget: usize) -> Option<String> {
        let base = if self.evidence.is_empty() {
            self.text.clone()
        } else {
            format!("{} [index evidence={}]", self.text, self.evidence.join(","))
        };
        if self.via.is_empty() && !self.via_truncated {
            return (base.chars().count() <= budget).then_some(base);
        }
        let incomplete = " [via not fully listed]";
        let full = format!("{base} [via={}]", self.via.join("; "));
        if !self.via_truncated && full.chars().count() <= budget {
            return Some(full);
        }
        if base.chars().count() + incomplete.chars().count() > budget {
            return None;
        }
        let mut examples = Vec::new();
        for example in &self.via {
            let mut candidate = examples.clone();
            candidate.push(example.as_str());
            let trial = format!("{base} [via={}]{}", candidate.join("; "), incomplete);
            if trial.chars().count() <= budget {
                examples = candidate;
            }
        }
        if examples.is_empty() {
            Some(format!("{base}{incomplete}"))
        } else {
            Some(format!(
                "{base} [via={}]{}",
                examples.join("; "),
                incomplete
            ))
        }
    }
}

impl EnrichmentDirection {
    fn note(&self, character_truncated: bool) -> String {
        let mut note = format!("  {} {}", self.label, self.scope);
        if self.entries.is_empty() {
            note.push_str("; no indexed neighbors");
        }
        if self.cap_truncated {
            if let Some(omitted) = self.omitted_imports {
                note.push_str(&format!("; omitted imports={omitted} (entry cap)"));
            } else {
                note.push_str("; entry cap reached (more neighbors not listed)");
            }
        }
        if character_truncated {
            note.push_str("; entries not fully listed (character budget)");
        }
        note
    }

    fn render_entries(&self, budget: usize) -> Vec<String> {
        let mut remaining = budget;
        let mut entries = Vec::new();
        for entry in &self.entries {
            // 只展示完整条目；较早的超长标识不妨碍继续考虑cap内的后续候选。
            if let Some(text) = entry.render(remaining.saturating_sub(5)) {
                let line = format!("    {text}");
                let cost = line.chars().count() + 1;
                if cost <= remaining {
                    remaining -= cost;
                    entries.push(line);
                }
            }
        }
        entries
    }
}

fn freshness_line(status: &str, files: &[String], budget: usize) -> String {
    let prefix = format!(
        "[Index freshness] status={status} related_files={} files=",
        files.len()
    );
    let incomplete = " (paths not fully listed)";
    let mut displayed = Vec::new();
    for file in files.iter().take(3) {
        let mut candidate = displayed.clone();
        candidate.push(display_text(file));
        let suffix = if candidate.len() == files.len() {
            ""
        } else {
            incomplete
        };
        let trial = format!("{prefix}{}{suffix}", candidate.join(","));
        if trial.chars().count() <= budget {
            displayed = candidate;
        }
    }
    let suffix = if displayed.len() == files.len() {
        ""
    } else {
        incomplete
    };
    format!("{prefix}{}{suffix}", displayed.join(","))
}

fn lines_cost(lines: &[String]) -> usize {
    lines.iter().map(|line| line.chars().count() + 1).sum()
}

/// Shortest form of the span line: prefix, symbol count and omission marker.
fn selection_minimum(names: &[String], total: usize) -> String {
    if names.is_empty() {
        return format!("[Read range] selected symbols={total} names=none");
    }
    let prefix = format!("[Read range] selected symbols={total} names=");
    format!("{prefix} (names not fully listed)")
}

/// Selected-symbol summary line, kept complete within `budget` characters.
///
/// Display omission never narrows the anchors the relation queries were run
/// with, so a truncated name list is only a rendering fact.
fn span_line(names: &[String], total: usize, budget: usize) -> Option<String> {
    let prefix = format!("[Read range] selected symbols={total} names=");
    let omission = " (names not fully listed)";
    if prefix.chars().count() + omission.chars().count() > budget {
        return None;
    }
    if names.is_empty() {
        return Some(format!("{prefix}none"));
    }
    let mut displayed: Vec<String> = Vec::new();
    for name in names {
        let mut candidate = displayed.clone();
        candidate.push(display_text(name));
        let mark = if candidate.len() < names.len() {
            omission
        } else {
            ""
        };
        if format!("{prefix}{}{mark}", candidate.join(","))
            .chars()
            .count()
            <= budget
        {
            displayed = candidate;
        }
    }
    let mark = if displayed.len() < names.len() {
        omission
    } else {
        ""
    };
    Some(format!("{prefix}{}{mark}", displayed.join(",")))
}

fn build_hook_output(
    enrichment: Option<Enrichment>,
    mut freshness: BTreeMap<&'static str, Vec<String>>,
) -> Result<Option<Value>, ClientError> {
    let statuses: Vec<_> = ["pending", "running", "retrying"]
        .into_iter()
        .filter_map(|status| {
            freshness.remove(status).map(|mut files| {
                files.sort();
                files.dedup();
                (status, files)
            })
        })
        .collect();
    if enrichment.is_none() && statuses.is_empty() {
        return Ok(None);
    }
    // 每行计入尾随换行；join末尾没有换行，因此容量补1。展示转义后的字符计入预算。
    let capacity =
        CONTEXT_MAX_CHARS - CONTEXT_OPEN.chars().count() - CONTEXT_CLOSE.chars().count() + 1;
    let mut lines = Vec::new();
    if !statuses.is_empty() {
        let related: BTreeSet<_> = statuses
            .iter()
            .flat_map(|(_, files)| files.iter())
            .collect();
        lines.push(format!(
            "[Index freshness] scope=current request related_files={}",
            related.len()
        ));
    }
    let mut status_lines: Vec<_> = statuses
        .iter()
        .map(|(status, files)| freshness_line(status, files, 0))
        .collect();
    let mut body_lines = Vec::new();
    let mut notes = Vec::new();
    let mut selection_line = None;
    if let Some(body) = &enrichment {
        // Reserve the worst-case note: whether the character-budget suffix is
        // appended is only known after rendering, so assuming it keeps the
        // total inside `capacity` instead of overshooting when truncation hits.
        notes = body
            .directions
            .iter()
            .map(|direction| direction.note(true))
            .collect();
        // A declared span always says how it was applied or why it was not;
        // an undeclared request keeps the unchanged file-level overview.
        // Reserve a minimal sentence here and let the shared budget widen it.
        selection_line = match &body.selection {
            SelectionNote::FileScope => None,
            SelectionNote::Degraded(reason) => Some(format!("[Read range] {reason}")),
            SelectionNote::Span { names, total } => span_line(
                names,
                *total,
                selection_minimum(names, *total).chars().count(),
            ),
        };
        // The scope sentence must agree with how the neighbors were selected;
        // a selected-symbol body labelled "file-level" contradicts its own
        // direction notes.
        let scope_line = match body.selection {
            SelectionNote::Span { .. } => CONTEXT_SCOPE_SPAN,
            _ => CONTEXT_SCOPE,
        };
        let fixed = lines_cost(&lines)
            + lines_cost(&status_lines)
            + lines_cost(&notes)
            + selection_line
                .as_deref()
                .map_or(0, |line| line.chars().count() + 1)
            + scope_line.chars().count()
            + 1;
        let header = if body.header.chars().count() + 1 <= capacity.saturating_sub(fixed) {
            body.header.clone()
        } else {
            "[Logic Context] current tool-request file (title not fully listed)".to_owned()
        };
        body_lines.push(header);
        body_lines.push(scope_line.to_owned());
    }
    let reserved = lines_cost(&lines)
        + lines_cost(&status_lines)
        + lines_cost(&body_lines)
        + lines_cost(&notes)
        + selection_line
            .as_deref()
            .map_or(0, |line| line.chars().count() + 1);
    let mut remaining = capacity.saturating_sub(reserved);
    // 先预留状态、数量和方向说明；每个状态最多展示三个完整路径。
    if !statuses.is_empty() {
        let extra = remaining / 4 / statuses.len();
        for (index, (status, files)) in statuses.iter().enumerate() {
            let previous = status_lines[index].chars().count();
            status_lines[index] = freshness_line(status, files, previous + extra);
        }
        remaining = capacity.saturating_sub(
            lines_cost(&lines)
                + lines_cost(&status_lines)
                + lines_cost(&body_lines)
                + lines_cost(&notes)
                + selection_line
                    .as_deref()
                    .map_or(0, |line| line.chars().count() + 1),
        );
    }
    lines.extend(status_lines);
    lines.extend(body_lines);
    if let Some(body) = enrichment {
        // Widen the span summary from its reserved minimum before the relation
        // entries compete for what is left.
        if let (Some(line), SelectionNote::Span { names, total }) =
            (selection_line.as_mut(), &body.selection)
        {
            if let Some(grown) = span_line(names, *total, remaining.saturating_sub(1)) {
                let before = line.chars().count() + 1;
                let after = grown.chars().count() + 1;
                // Only widen: the reservation already accounted for `before`.
                if after > before {
                    remaining = remaining.saturating_sub(after - before);
                    *line = grown;
                }
            }
        }
        let active = body
            .directions
            .iter()
            .filter(|direction| !direction.entries.is_empty())
            .count();
        let share = if active == 0 { 0 } else { remaining / active };
        let mut rendered: Vec<_> = body
            .directions
            .iter()
            .map(|direction| {
                direction.render_entries(if direction.entries.is_empty() {
                    0
                } else {
                    share
                })
            })
            .collect();
        let mut spare =
            remaining.saturating_sub(rendered.iter().map(|entries| lines_cost(entries)).sum());
        // 只借用其他方向未使用的预算，保留其首轮份额；仍按BINARY候选顺序渲染。
        for (index, direction) in body.directions.iter().enumerate() {
            if direction.entries.is_empty() || spare == 0 {
                continue;
            }
            let previous = lines_cost(&rendered[index]);
            rendered[index] = direction.render_entries(previous + spare);
            spare = spare + previous - lines_cost(&rendered[index]);
        }
        for (direction, entries) in body.directions.iter().zip(rendered) {
            lines.push(direction.note(entries.len() < direction.entries.len()));
            lines.extend(entries);
        }
    }
    // The span summary belongs with the body it describes, regardless of
    // whether any direction had entries to render.
    if let Some(line) = selection_line {
        match lines
            .iter()
            .position(|existing| existing.starts_with("[Logic Context]"))
        {
            Some(index) => lines.insert(index + 1, line),
            None => lines.push(line),
        }
    }
    let context = format!("{CONTEXT_OPEN}{}{CONTEXT_CLOSE}", lines.join("\n"));
    debug_assert!(context.chars().count() <= CONTEXT_MAX_CHARS);
    Ok(Some(json!({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "additionalContext": context,
        }
    })))
}

fn emit_diagnostic(error: &ClientError) {
    eprintln!("remy-hook: {}: {}", error.kind, sanitize(&error.detail));
}

fn sanitize(message: &str) -> String {
    let mut output = message.to_owned();
    for key in ["REMY_LLM_API_KEY", "OPENAI_API_KEY"] {
        if let Ok(secret) = env::var(key) {
            if !secret.is_empty() {
                output = output.replace(&secret, "<redacted>");
            }
        }
    }
    if let Ok(user_home) = crate::runtime::user_home() {
        output = output.replace(&user_home.to_string_lossy().to_string(), "~");
    }
    output
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn typed_input_ignores_write_content() {
        // Exercises the production reader entry, not a derived fixture type.
        let input = input::decode_reader(
            r#"{"tool_name":"Write","tool_input":{"file_path":"a.py","content":"large"},"cwd":"repo"}"#
                .as_bytes(),
        )
        .unwrap();
        assert_eq!(input.tool_name, "Write");
        assert_eq!(input.file_path.as_deref(), Some("a.py"));
        assert_eq!(input.cwd, "repo");
        assert_eq!(input.offset, Field::Missing);
        assert_eq!(input.limit, Field::Missing);
    }

    fn decode(payload: &str) -> Result<HookInput, serde_json::Error> {
        input::decode_reader(payload.as_bytes())
    }

    #[test]
    fn range_fields_keep_their_acceptance_surface() {
        let declared =
            decode(r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","limit":3}}"#).unwrap();
        assert_eq!(declared.limit, Field::Valid(3));
        assert_eq!(declared.offset, Field::Missing);
        assert_eq!(
            declared_range(&declared),
            Some(DeclaredRange::Span { start: 1, end: 3 })
        );

        let offset = decode(
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":2,"limit":3}}"#,
        )
        .unwrap();
        assert_eq!(
            declared_range(&offset),
            Some(DeclaredRange::Span { start: 2, end: 4 })
        );

        // A missing limit is a plain file read, not an explained degradation.
        let absent = decode(r#"{"tool_name":"Read","tool_input":{"file_path":"a.py"}}"#).unwrap();
        assert_eq!(declared_range(&absent), None);

        // An explicit but unusable offset must not silently become 1.
        for payload in [
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":null,"limit":3}}"#,
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":0,"limit":3}}"#,
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":-1,"limit":3}}"#,
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":true,"limit":3}}"#,
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":"2","limit":3}}"#,
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":1.0,"limit":3}}"#,
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":1e0,"limit":3}}"#,
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":[1],"limit":3}}"#,
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":1,"offset":2,"limit":3}}"#,
        ] {
            let decoded = decode(payload).unwrap();
            assert_eq!(
                declared_range(&decoded),
                Some(DeclaredRange::Invalid),
                "{payload}"
            );
        }
    }

    #[test]
    fn unusable_numbers_degrade_instead_of_failing_the_request() {
        // 1e400 and over-long integers are valid JSON; today's derive path
        // rejects them outright, and the new path must only lose the range.
        for payload in [
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","limit":1e400}}"#,
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","limit":18446744073709551616}}"#,
        ] {
            let decoded = decode(payload).unwrap();
            assert_eq!(decoded.file_path.as_deref(), Some("a.py"));
            assert_eq!(decoded.limit, Field::Invalid);
        }

        // A repeat after a valid value is unusable, but later fields still load.
        let repeated =
            decode(r#"{"tool_name":"Read","tool_input":{"limit":1,"limit":2,"file_path":"a.py"}}"#)
                .unwrap();
        assert_eq!(repeated.limit, Field::Invalid);
        assert_eq!(repeated.file_path.as_deref(), Some("a.py"));
    }

    #[test]
    fn span_interval_stays_within_the_safe_integer_range() {
        let max = input::MAX_SAFE_INTEGER;
        let exact = decode(&format!(
            r#"{{"tool_name":"Read","tool_input":{{"file_path":"a.py","offset":{max},"limit":1}}}}"#
        ))
        .unwrap();
        assert_eq!(
            declared_range(&exact),
            Some(DeclaredRange::Span {
                start: max,
                end: max
            })
        );

        let overflow = decode(&format!(
            r#"{{"tool_name":"Read","tool_input":{{"file_path":"a.py","offset":{max},"limit":2}}}}"#
        ))
        .unwrap();
        assert_eq!(declared_range(&overflow), Some(DeclaredRange::Invalid));
    }

    #[test]
    fn non_read_tools_keep_the_file_scope() {
        // Non-Read tools never publish a range notice, whatever they carry.
        for tool in ["Glob", "Grep", "Write", "Edit"] {
            let decoded = decode(&format!(
                r#"{{"tool_name":"{tool}","tool_input":{{"file_path":"a.py","limit":-1,"limit":0}}}}"#
            ))
            .unwrap();
            assert_eq!(declared_range(&decoded), None, "{tool}");
        }
    }

    #[test]
    fn an_undeclared_read_stays_silent_but_a_bad_declaration_speaks() {
        // A plain read adds no notice; only a declaration the tool made can
        // degrade, and that degradation is reported.
        let plain = decode(r#"{"tool_name":"Read","tool_input":{"file_path":"a.py"}}"#).unwrap();
        assert_eq!(declared_range(&plain), None);

        let offset_only =
            decode(r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","offset":5}}"#).unwrap();
        assert_eq!(declared_range(&offset_only), None);

        let bad =
            decode(r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","limit":0}}"#).unwrap();
        assert_eq!(declared_range(&bad), Some(DeclaredRange::Invalid));
    }

    #[test]
    fn known_fields_keep_their_former_rejections() {
        for payload in [
            r#"{"tool_input":{"file_path":null,"file_path":"a.py"}}"#,
            r#"{"tool_input":{"path":null,"path":"a.py"}}"#,
            r#"{"tool_name":"Read","tool_name":"Write"}"#,
            r#"{"tool_input":{},"tool_input":{}}"#,
            r#"{"cwd":"repo","cwd":"repo"}"#,
            r#"{"tool_input":{"file_path":1}}"#,
        ] {
            assert!(decode(payload).is_err(), "{payload}");
        }
        // Trailing content and truncation still fail the whole request.
        for payload in [
            r#"{"tool_name":"Read"}{}"#,
            r#"{"tool_name":"Read","tool_input":{}"#,
        ] {
            assert!(decode(payload).is_err(), "{payload}");
        }
    }

    #[test]
    fn old_object_and_sequence_forms_are_preserved() {
        let sequence = decode(r#"["Read",["a.py",null],"repo"]"#).unwrap();
        assert_eq!(sequence.tool_name, "Read");
        assert_eq!(sequence.file_path.as_deref(), Some("a.py"));
        assert_eq!(sequence.cwd, "repo");
        assert_eq!(sequence.limit, Field::Missing);

        let partial = decode(r#"["Read"]"#).unwrap();
        assert_eq!(partial.file_path, None);
        assert_eq!(partial.cwd, current_dir_text());

        assert!(decode(r#"["Read",[],"repo",1]"#).is_err());
        assert!(decode(r#"["Read",["a.py",null,1],"repo"]"#).is_err());
    }

    fn current_dir_text() -> String {
        std::env::current_dir()
            .unwrap_or_default()
            .to_string_lossy()
            .into_owned()
    }

    #[test]
    fn ignored_values_keep_their_former_escape_tolerance() {
        // Unpaired surrogates inside an ignored value were always consumed;
        // only the real string-decode path rejects them.
        let ignored = decode(
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py","limit":"\uDEAD","unknown":{"\uD800":1}}}"#,
        )
        .unwrap();
        assert_eq!(ignored.limit, Field::Invalid);

        assert!(decode(r#"{"tool_input":{"file_path":"\uDEAD"}}"#).is_err());
        assert!(decode(r#"{"tool_input":{"file_path":"a.py","limit":"\q"}}"#).is_err());
    }

    #[test]
    fn short_reads_and_buffers_do_not_change_classification() {
        struct Short<'a> {
            bytes: &'a [u8],
            position: usize,
            chunk: usize,
        }
        impl std::io::Read for Short<'_> {
            fn read(&mut self, buffer: &mut [u8]) -> std::io::Result<usize> {
                let count = buffer
                    .len()
                    .min(self.chunk)
                    .min(self.bytes.len() - self.position);
                buffer[..count].copy_from_slice(&self.bytes[self.position..self.position + count]);
                self.position += count;
                Ok(count)
            }
        }
        let payload = r#"{"tool_name":"Read","tool_input":{"offset":2,"limit":3,"file_path":"a.py"},"cwd":"repo"}"#;
        for chunk in [1, 2, 3, 7, usize::MAX] {
            let decoded = input::decode_reader(Short {
                bytes: payload.as_bytes(),
                position: 0,
                chunk,
            })
            .unwrap();
            assert_eq!(decoded.offset, Field::Valid(2), "chunk {chunk}");
            assert_eq!(decoded.limit, Field::Valid(3), "chunk {chunk}");
            assert_eq!(
                declared_range(&decoded),
                Some(DeclaredRange::Span { start: 2, end: 4 })
            );
        }

        // A read error closes the window and leaves no state behind.
        struct Fail(&'static [u8], bool);
        impl std::io::Read for Fail {
            fn read(&mut self, buffer: &mut [u8]) -> std::io::Result<usize> {
                if self.1 {
                    return Err(std::io::Error::new(std::io::ErrorKind::Other, "boom"));
                }
                let count = buffer.len().min(self.0.len());
                buffer[..count].copy_from_slice(&self.0[..count]);
                self.1 = true;
                Ok(count)
            }
        }
        assert!(input::decode_reader(Fail(payload.as_bytes(), false)).is_err());
        assert!(input::decode_reader(payload.as_bytes()).is_ok());
    }

    #[test]
    fn span_summary_fits_its_budget_and_never_truncates_a_name() {
        let names: Vec<String> = (0..32)
            .map(|index| format!("{}name{index:02}", "长".repeat(60)))
            .collect();
        let full = span_line(&names, names.len(), usize::MAX).unwrap();
        assert!(full.contains("selected symbols=32"));

        let tight = selection_minimum(&names, names.len()).chars().count();
        let minimal = span_line(&names, names.len(), tight).unwrap();
        assert_eq!(minimal.chars().count(), tight);
        for name in &names {
            let escaped = display_text(name);
            let shown = minimal.contains(&escaped);
            let omitted = minimal.contains("names not fully listed");
            assert!(shown || omitted, "a name was cut in half: {minimal}");
        }

        assert_eq!(
            selection_minimum(&names[..3], 32).contains("names not fully listed"),
            true
        );
    }

    #[test]
    fn source_path_normalization_preserves_project_boundary() {
        let root = tempfile::tempdir().unwrap();
        let source = root.path().join("sub").join("main.py");
        fs::create_dir_all(source.parent().unwrap()).unwrap();
        fs::write(&source, "x = 1\n").unwrap();
        assert_eq!(
            normalize_source_path(root.path(), source.to_str().unwrap()).as_deref(),
            Some("sub/main.py")
        );
        assert_eq!(
            normalize_source_path(root.path(), "sub/deleted.py").as_deref(),
            Some("sub/deleted.py")
        );
        assert_eq!(
            normalize_source_path(root.path(), "src/state.rs").as_deref(),
            Some("src/state.rs")
        );
        assert!(normalize_source_path(root.path(), "../outside.py").is_none());
        assert!(normalize_source_path(root.path(), "notes.txt").is_none());
    }

    #[test]
    fn signature_truncation_counts_unicode_characters() {
        assert_eq!(format_signature("甲乙丙,丁", 3), "甲乙丙... (2 args)");
    }

    #[test]
    fn freshness_output_is_sorted_and_structured() {
        let mut freshness = BTreeMap::new();
        freshness.insert("pending", vec!["b.py".to_owned(), "a.py".to_owned()]);
        let output = build_hook_output(None, freshness).unwrap().unwrap();
        assert_eq!(
            output["hookSpecificOutput"]["additionalContext"],
            "<logic_context>\n[Index freshness] scope=current request related_files=2\n[Index freshness] status=pending related_files=2 files=a.py,b.py\n</logic_context>"
        );
    }

    fn fixture_config(db_path: PathBuf) -> HookConfig {
        HookConfig {
            db_path,
            tier_full_max: 200,
            tier_mid_max: 1000,
            cap: 15,
            cap_large: 10,
            sig_max: 80,
        }
    }

    fn seed_body(connection: &Connection) {
        connection.execute_batch(scanner_core::SCHEMA_SQL).unwrap();
        connection
            .execute_batch(
                "INSERT INTO files(path,struct_hash,layer,imports) VALUES \
             ('main.py','h','Original','[]'),('utils.py','h','Original','[]'); \
             INSERT INTO symbols(file_path,name,type,args,lineno,end_lineno) VALUES \
             ('utils.py','helper','function','(original)',11,12); \
             INSERT INTO edges(source_file,caller,callee,callee_file,callee_qualified,provenance) \
             VALUES ('main.py','run','helper','utils.py','utils.py::helper','definite');",
            )
            .unwrap();
    }

    #[test]
    fn complete_context_counts_unicode_at_budget_boundary() {
        let overhead = CONTEXT_OPEN.chars().count()
            + CONTEXT_CLOSE.chars().count()
            + CONTEXT_SCOPE.chars().count()
            + 1;
        for size in [3_999, 4_000, 4_001] {
            let body = Enrichment {
                header: "界".repeat(size - overhead),
                selection: SelectionNote::FileScope,
                directions: Vec::new(),
            };
            let output = build_hook_output(Some(body), BTreeMap::new())
                .unwrap()
                .unwrap();
            let context = output["hookSpecificOutput"]["additionalContext"]
                .as_str()
                .unwrap();
            if size <= CONTEXT_MAX_CHARS {
                assert_eq!(context.chars().count(), size);
                assert!(context.len() > context.chars().count());
            } else {
                assert!(!context.contains('界'));
                assert!(context.contains("title not fully listed"));
            }
            assert!(context.chars().count() <= CONTEXT_MAX_CHARS);
        }
        assert!(build_hook_output(None, BTreeMap::new()).unwrap().is_none());
    }

    #[test]
    fn evidence_and_full_entries_remain_bounded() {
        for size in [3_999, 4_000, 4_001] {
            let entry = EnrichmentEntry {
                text: "中".repeat(size),
                evidence: Vec::new(),
                via: Vec::new(),
                via_truncated: false,
            };
            assert_eq!(entry.render(CONTEXT_MAX_CHARS).is_some(), size <= 4_000);
        }
        let body = Enrichment {
            header: "[Logic Context] main.py".to_owned(),
            selection: SelectionNote::FileScope,
            directions: vec![EnrichmentDirection {
                label: "Calls into:",
                scope: "file-level outgoing".to_owned(),
                entries: vec![EnrichmentEntry {
                    text: "utils.py::helper".to_owned(),
                    evidence: vec!["definite", "inferred", "missing", "unknown"],
                    via: vec!["界".repeat(4_000)],
                    via_truncated: true,
                }],
                cap_truncated: false,
                omitted_imports: None,
            }],
        };
        let mut freshness = BTreeMap::new();
        for status in ["pending", "running", "retrying"] {
            freshness.insert(
                status,
                vec!["界".repeat(8_000), "a.py".to_owned(), "a.py".to_owned()],
            );
        }
        let output = build_hook_output(Some(body), freshness).unwrap().unwrap();
        let context = output["hookSpecificOutput"]["additionalContext"]
            .as_str()
            .unwrap();
        for status in ["pending", "running", "retrying"] {
            assert!(context.contains(&format!("status={status} related_files=2")));
        }
        assert!(context.contains("definite,inferred,missing,unknown"));
        assert!(context.contains("via not fully listed"));
        assert!(!context.contains('界'));
        assert!(context.chars().count() <= 4_000);
    }

    #[test]
    fn via_with_embedded_nul_is_bounded_before_display() {
        let connection = Connection::open_in_memory().unwrap();
        seed_body(&connection);
        let config = fixture_config(PathBuf::new());
        for size in [4_500, 10_000] {
            let via = format!("\0{}", "界".repeat(size));
            connection
                .execute("UPDATE edges SET via=?1", [via.as_str()])
                .unwrap();
            let body = build_enrichment(&connection, "main.py", &config, None)
                .unwrap()
                .unwrap();
            let entry = &body.directions[0].entries[0];
            assert!(entry.via.is_empty());
            assert!(entry.via_truncated);
        }
    }

    #[test]
    fn body_snapshot_pins_span_selection_and_releases_on_error() {
        // Span selection reads spans, occurrences and edges; all of them must
        // come from the same snapshot, and the transaction must still be
        // released on every exit path.
        use std::sync::{Arc, Barrier};
        let directory = tempfile::tempdir().unwrap();
        let db_path = directory.path().join("logic_index.db");
        let writer = Connection::open(&db_path).unwrap();
        writer.execute_batch("PRAGMA journal_mode=WAL;").unwrap();
        seed_body(&writer);
        writer
            .execute_batch(
                // `run` backs the existing edge's caller so the unattributed
                // check does not pre-empt span selection.
                "INSERT INTO symbols(file_path,name,type,args,lineno,end_lineno) \
                 VALUES ('main.py','run','function','()',1,5); \
                 INSERT INTO symbols(file_path,name,type,args,lineno,end_lineno) \
                 VALUES ('main.py','focus','function','(original)',20,30);",
            )
            .unwrap();
        drop(writer);
        let reader =
            Connection::open_with_flags(&db_path, OpenFlags::SQLITE_OPEN_READ_ONLY).unwrap();
        let config = fixture_config(db_path.clone());
        let declared = Some(DeclaredRange::Span { start: 20, end: 30 });
        let snapshot = Transaction::new_unchecked(&reader, TransactionBehavior::Deferred).unwrap();
        // Touch the snapshot before the writer commits; a Deferred transaction
        // only pins its read view once it actually reads.
        let _: i64 = snapshot
            .query_row("SELECT COUNT(*) FROM symbols", [], |row| row.get(0))
            .unwrap();
        let gate = Arc::new(Barrier::new(2));
        let writer_gate = gate.clone();
        let thread = std::thread::spawn(move || {
            let connection = Connection::open(db_path).unwrap();
            writer_gate.wait();
            // Move the span out of the read window and rename the neighbor.
            connection
                .execute_batch(
                    "BEGIN; UPDATE symbols SET lineno=90, end_lineno=99 WHERE name='focus'; \
                     UPDATE symbols SET args='(updated)'; COMMIT;",
                )
                .unwrap();
        });
        gate.wait();
        thread.join().unwrap();
        let old = collect_enrichment(&snapshot, "main.py", &config, declared).unwrap();
        let output = build_hook_output(old, BTreeMap::new()).unwrap().unwrap();
        let context = output["hookSpecificOutput"]["additionalContext"]
            .as_str()
            .unwrap();
        assert!(context.contains("selected symbols=1"), "{context}");
        // The pre-commit span still selects `focus`; the writer's move to
        // lines 90-99 has not been observed by this snapshot.
        assert!(context.contains("names=focus"), "{context}");
        snapshot.rollback().unwrap();
        // The next call sees the committed move, so the span no longer matches.
        let new = build_enrichment(&reader, "main.py", &config, declared).unwrap();
        let output = build_hook_output(new, BTreeMap::new()).unwrap().unwrap();
        let context = output["hookSpecificOutput"]["additionalContext"]
            .as_str()
            .unwrap();
        assert!(!context.contains("selected symbols=1"), "{context}");
        assert!(reader.is_autocommit());
        // Dropping the span tables degrades rather than failing, and the
        // transaction is still released.
        let writer = Connection::open(&reader.path().unwrap()).unwrap();
        writer
            .execute_batch("ALTER TABLE symbol_occurrences RENAME TO moved_occurrences;")
            .unwrap();
        let degraded = build_enrichment(&reader, "main.py", &config, declared)
            .unwrap()
            .expect("file still answers at file scope");
        assert!(matches!(
            degraded.selection,
            SelectionNote::Degraded("index lacks span data")
        ));
        assert!(reader.is_autocommit());
    }

    #[test]
    fn body_snapshot_survives_concurrent_commit() {
        use std::sync::{Arc, Barrier};
        let directory = tempfile::tempdir().unwrap();
        let db_path = directory.path().join("logic_index.db");
        let writer = Connection::open(&db_path).unwrap();
        writer.execute_batch("PRAGMA journal_mode=WAL;").unwrap();
        seed_body(&writer);
        drop(writer);
        let reader =
            Connection::open_with_flags(&db_path, OpenFlags::SQLITE_OPEN_READ_ONLY).unwrap();
        let config = fixture_config(db_path.clone());
        let snapshot = Transaction::new_unchecked(&reader, TransactionBehavior::Deferred).unwrap();
        let layer: String = snapshot
            .query_row("SELECT layer FROM files WHERE path='main.py'", [], |row| {
                row.get(0)
            })
            .unwrap();
        assert_eq!(layer, "Original");
        let gate = Arc::new(Barrier::new(2));
        let writer_gate = gate.clone();
        let thread = std::thread::spawn(move || {
            let connection = Connection::open(db_path).unwrap();
            writer_gate.wait();
            connection
                .execute_batch(
                    "BEGIN; UPDATE files SET layer='Updated'; \
                 UPDATE symbols SET args='(updated)'; \
                 UPDATE edges SET provenance='inferred', via='observer'; COMMIT;",
                )
                .unwrap();
        });
        gate.wait();
        thread.join().unwrap();
        let old = collect_enrichment(&snapshot, "main.py", &config, None).unwrap();
        let output = build_hook_output(old, BTreeMap::new()).unwrap().unwrap();
        let context = output["hookSpecificOutput"]["additionalContext"]
            .as_str()
            .unwrap();
        assert!(context.contains("Original") && context.contains("(original)"));
        assert!(context.contains("evidence=definite"));
        assert!(!context.contains("Updated") && !context.contains("inferred"));
        snapshot.rollback().unwrap();
        let new = build_enrichment(&reader, "main.py", &config, None).unwrap();
        let output = build_hook_output(new, BTreeMap::new()).unwrap().unwrap();
        let context = output["hookSpecificOutput"]["additionalContext"]
            .as_str()
            .unwrap();
        assert!(context.contains("Updated") && context.contains("(updated)"));
        assert!(context.contains("evidence=inferred"));
        assert!(reader.is_autocommit());
    }

    #[test]
    fn body_snapshot_releases_on_success_and_error() {
        let directory = tempfile::tempdir().unwrap();
        let db_path = directory.path().join("logic_index.db");
        let writer = Connection::open(&db_path).unwrap();
        seed_body(&writer);
        let reader =
            Connection::open_with_flags(&db_path, OpenFlags::SQLITE_OPEN_READ_ONLY).unwrap();
        let config = fixture_config(db_path);
        assert!(build_enrichment(&reader, "main.py", &config, None)
            .unwrap()
            .is_some());
        assert!(reader.is_autocommit());
        assert!(build_enrichment(&reader, "absent.py", &config, None)
            .unwrap()
            .is_none());
        assert!(reader.is_autocommit());
        writer
            .execute_batch("ALTER TABLE edges RENAME COLUMN provenance TO absent_provenance;")
            .unwrap();
        assert!(build_enrichment(&reader, "main.py", &config, None).is_err());
        assert!(reader.is_autocommit());
        writer.execute_batch("BEGIN EXCLUSIVE; ROLLBACK;").unwrap();
    }

    #[test]
    fn every_job_status_has_a_locked_action() {
        assert_eq!(job_action(JobStatus::Succeeded), JobAction::None);
        assert_eq!(job_action(JobStatus::Pending), JobAction::Promote);
        assert_eq!(job_action(JobStatus::Running), JobAction::Running);
        for status in [
            JobStatus::CancelRequested,
            JobStatus::Failed,
            JobStatus::Cancelled,
            JobStatus::Superseded,
        ] {
            assert_eq!(job_action(status), JobAction::Retry);
        }
    }
}
