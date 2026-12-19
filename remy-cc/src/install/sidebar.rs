//! Optional session sidebar. Files belong to the install manifest, but only an
//! explicit opt-in may add a directory to Claude Code's shared search path.

use super::manifest::{self, LoadedManifest, Manifest};
use super::{lock, ops, pyprobe, storage, InstallError, Roots};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::path::Path;
use std::process::ExitCode;

pub(super) const FILES: &str = include_str!("../../sidebar-files.txt");
pub(super) const DIR: &str = "mods/session-sidebar";
pub(super) const RUNTIME: &str = "mods/session-sidebar/hooks/runtime.ts";
const KEY: &str = "CLAUDE_CODE_PLUGIN_DIRS";
const SEPARATOR: char = if cfg!(windows) { ';' } else { ':' };

#[derive(Clone, Copy, Debug, clap::ValueEnum)]
pub(crate) enum Action {
    Status,
    Enable,
    Disable,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Registration {
    path: String,
    settings: std::path::PathBuf,
    restore_empty: bool,
}

pub(super) fn runtime(language: &str, python: &str) -> Vec<u8> {
    // JSON string literals also quote quotes, backslashes and newlines in paths.
    format!(
        "export const python: string = {};\nexport const language: string = {};\n",
        json!(python),
        json!(language)
    )
    .into_bytes()
}

fn directory(root: &Path) -> Result<String, InstallError> {
    let path = root.join(DIR.replace('/', std::path::MAIN_SEPARATOR_STR));
    let path = path
        .to_str()
        .filter(|p| path.is_absolute() && !p.contains([SEPARATOR, '"', '\r', '\n']))
        .ok_or_else(|| {
            InstallError::metadata("sidebar requires an absolute, representable plugin directory")
        })?;
    Ok(path.to_owned())
}

fn dirs(doc: &Value) -> Result<Option<&str>, InstallError> {
    let Some(env) = doc.get("env") else {
        return Ok(None);
    };
    let object = env
        .as_object()
        .ok_or_else(|| InstallError::metadata("settings env must be an object"))?;
    object
        .get(KEY)
        .map(|v| {
            v.as_str()
                .ok_or_else(|| InstallError::metadata("CLAUDE_CODE_PLUGIN_DIRS must be a string"))
        })
        .transpose()
}

// Resolve each existing prefix, including links. The directory being installed
// may not exist yet; normalize the rest without requiring its creation.
fn identity(path: &Path) -> std::path::PathBuf {
    use std::path::Component;
    let mut result = std::path::PathBuf::new();
    for part in path.components() {
        match part {
            Component::ParentDir => {
                result.pop();
            }
            Component::CurDir => {}
            Component::Normal(name) => {
                result.push(name);
                if let Ok(resolved) = result.canonicalize() {
                    result = resolved;
                }
            }
            _ => result.push(part),
        }
    }
    result
}

fn local_path(raw: &str) -> Option<std::path::PathBuf> {
    let text = raw.trim().trim_matches('"');
    if text.starts_with("//") || text.starts_with("\\\\") {
        return None;
    }
    let path = Path::new(text);
    if let Ok(tail) = path.strip_prefix("~") {
        return Some(super::user_home().ok()?.join(tail));
    }
    path.is_absolute().then(|| path.to_owned())
}

fn same_path(left: &str, right: &Path) -> bool {
    let Some(path) = local_path(left) else {
        return false;
    };
    let a = identity(&path);
    let b = identity(right);
    a == b
        || (cfg!(windows)
            && a.to_string_lossy()
                .eq_ignore_ascii_case(&b.to_string_lossy()))
}

impl Registration {
    pub(super) fn check_owner(&self, claude: &Path, root: &Path) -> Result<(), InstallError> {
        if self.path != directory(root)? || self.settings != identity(claude).join("settings.json")
        {
            return Err(InstallError::runtime("sidebar registered for a different configuration; check CLAUDE_CONFIG_DIR and REMY_CC_HOME"));
        }
        Ok(())
    }
}

fn other_sidebar(raw: &str) -> bool {
    if let Some(root) = local_path(raw) {
        let file = root.join(".claude-plugin/plugin.json");
        if file.is_file() {
            if let Ok(doc) = storage::load_json(&file) {
                if let Some(name) = doc.get("name").and_then(Value::as_str) {
                    return name == "session-sidebar";
                }
            }
        }
    }
    raw.trim()
        .trim_matches('"')
        .trim_end_matches(['/', '\\'])
        .rsplit(['/', '\\'])
        .next()
        .is_some_and(|name| name.eq_ignore_ascii_case("session-sidebar"))
}

fn conflicts(doc: &Value, paths: &str, owned: Option<&Registration>) -> bool {
    let mut seen = false;
    paths.split(SEPARATOR).any(|s| {
        if !seen && owned.is_some_and(|r| r.path == s) {
            seen = true;
            false
        } else {
            other_sidebar(s)
        }
    }) || doc
        .get("enabledPlugins")
        .and_then(Value::as_object)
        .is_some_and(|plugins| {
            plugins.iter().any(|(k, v)| {
                k.split('@').next() == Some("session-sidebar") && v.as_bool() == Some(true)
            })
        })
}

fn registered(doc: &Value, reg: &Registration) -> bool {
    dirs(doc)
        .ok()
        .flatten()
        .is_some_and(|list| list.split(SEPARATOR).any(|s| s == reg.path))
}

/// Check before writing the payload. Even a default install must not activate
/// code via an unowned entry pointing at the future deployment directory.
pub(super) fn plan(
    doc: &Value,
    root: &Path,
    claude: &Path,
    prior: Option<&Registration>,
    opt_in: bool,
    has_python: bool,
) -> Result<Option<Registration>, InstallError> {
    let list = dirs(doc)?;
    if list.is_none() && prior.is_none() && !opt_in {
        return Ok(None);
    }
    let paths = list.unwrap_or_default();
    if let Some(reg) = prior {
        reg.check_owner(claude, root)?;
    }
    let active = prior.filter(|r| registered(doc, r));
    if active.is_none()
        && paths
            .split(SEPARATOR)
            .any(|s| same_path(s, &root.join(DIR)))
    {
        return Err(InstallError::runtime(
            "unmanaged sidebar path already present; remove it before installing",
        ));
    }
    if active.is_none() && !opt_in {
        return Ok(None);
    }
    if conflicts(doc, paths, active) {
        return Err(InstallError::runtime(
            "another session-sidebar is registered; disable the other copy first",
        ));
    }
    if !has_python {
        return Err(InstallError::runtime("session-sidebar requires Python 3.10+; make Python available or disable the sidebar before updating"));
    }
    Ok(Some(active.cloned().unwrap_or(Registration {
        path: directory(root)?,
        settings: identity(claude).join("settings.json"),
        restore_empty: list == Some(""),
    })))
}

fn add(doc: &mut Value, reg: &Registration) -> Result<(), InstallError> {
    if registered(doc, reg) {
        return Ok(());
    }
    let path = match dirs(doc)? {
        Some(s) if !s.is_empty() => format!("{s}{SEPARATOR}{}", reg.path),
        _ => reg.path.clone(),
    };
    doc["env"][KEY] = Value::String(path);
    Ok(())
}

pub(super) fn remove(doc: &mut Value, root: &Path, reg: &Registration) -> Result<(), InstallError> {
    if reg.path != directory(root)? {
        return Err(InstallError::metadata(
            "unexpected sidebar directory in manifest",
        ));
    }
    let Some(paths) = dirs(doc)? else {
        return Ok(());
    };
    let mut parts: Vec<_> = paths.split(SEPARATOR).collect();
    let Some(index) = parts.iter().position(|s| *s == reg.path) else {
        return Ok(());
    };
    parts.remove(index);
    if parts.is_empty() && !reg.restore_empty {
        doc["env"]
            .as_object_mut()
            .expect("validated env")
            .remove(KEY);
    } else {
        doc["env"][KEY] = Value::String(parts.join(&SEPARATOR.to_string()));
    }
    Ok(())
}

pub(super) fn verify(doc: &Value, root: &Path, reg: &Registration) -> Result<(), InstallError> {
    if reg.path != directory(root)? || !registered(doc, reg) {
        return Err(InstallError::runtime(
            "sidebar registration missing or changed; run remy-cc sidebar enable or disable",
        ));
    }
    if conflicts(doc, dirs(doc)?.unwrap_or_default(), Some(reg)) {
        return Err(InstallError::runtime(
            "multiple session-sidebar registrations",
        ));
    }
    Ok(())
}

fn payload_reason(root: &Path, manifest: &Manifest) -> &'static str {
    for path in FILES.lines() {
        let Some(file) = manifest
            .files
            .iter()
            .find(|f| f.root == manifest::ROOT_REMY && f.path == path)
        else {
            return "not_installed";
        };
        if storage::sha256_file(&root.join(path)).ok().as_ref() != Some(&file.sha256) {
            return "modified";
        }
    }
    let descriptor = pyprobe::descriptor_path(root);
    let Some(record) = manifest
        .files
        .iter()
        .find(|f| f.root == manifest::ROOT_REMY && f.path == pyprobe::DESCRIPTOR_RELATIVE_PATH)
    else {
        return "missing_python";
    };
    if storage::sha256_file(&descriptor).ok().as_ref() != Some(&record.sha256) {
        return "modified";
    }
    if !storage::load_json(&descriptor).is_ok_and(|d| {
        d.get("executable")
            .and_then(Value::as_str)
            .is_some_and(|p| {
                Path::new(p).is_absolute()
                    && Path::new(p).is_file()
                    && pyprobe::probe_executable(p).is_ok()
            })
    }) {
        return "missing_python";
    }
    ""
}

fn status(enabled: bool, reason: &str) -> Value {
    json!({"enabled":enabled,"available":reason.is_empty(),"reason":reason})
}

/// Persist ownership first on enable, last on disable. A failure between
/// writes leaves at most a stale claim, never an untracked active path.
pub(super) fn activate(
    roots: &Roots,
    doc: &Value,
    reg: &Registration,
) -> Result<bool, InstallError> {
    reg.check_owner(&roots.claude_root, &roots.remy_root)?;
    let mut next = doc.clone();
    add(&mut next, reg)?;
    if next != *doc {
        ops::write_sidebar_settings(roots, doc, &next)?;
    }
    Ok(next != *doc)
}

pub(super) fn manage(roots: &Roots, action: Action) -> Result<Value, InstallError> {
    let root = &roots.remy_root;
    if !manifest::manifest_path(root).is_file() && matches!(action, Action::Status) {
        return Ok(status(false, "not_installed"));
    }
    let _lock = lock::acquire(root)?;
    let Some(LoadedManifest::Current(mut install)) = manifest::load(root)? else {
        return if matches!(action, Action::Status) {
            Ok(status(false, "not_installed"))
        } else {
            Err(InstallError::runtime("install Remy-CC first"))
        };
    };
    let mut doc = match ops::load_settings(&roots.claude_root.join("settings.json")) {
        Ok(doc) if dirs(&doc).is_ok() => doc,
        _ if matches!(action, Action::Status) => return Ok(status(false, "invalid_settings")),
        _ => return Err(InstallError::metadata("invalid sidebar settings")),
    };
    if let Some(reg) = &install.settings_claim.sidebar {
        reg.check_owner(&roots.claude_root, root)?;
    }
    if matches!(action, Action::Disable) {
        if let Some(reg) = install.settings_claim.sidebar.take() {
            let before = doc.clone();
            remove(&mut doc, root, &reg)?;
            if before != doc {
                ops::write_sidebar_settings(roots, &before, &doc)?;
            }
            install.write(root)?;
        }
    }
    let prior = install.settings_claim.sidebar.as_ref();
    let enabled = prior.is_some_and(|r| registered(&doc, r));
    let mut reason = if directory(root).is_err() {
        "invalid_settings"
    } else {
        payload_reason(root, &install)
    };
    if conflicts(&doc, dirs(&doc)?.unwrap_or_default(), prior) {
        reason = "conflict";
    }
    if matches!(action, Action::Enable) {
        if !reason.is_empty() {
            return Err(InstallError::runtime(format!(
                "cannot enable session-sidebar: {reason}"
            )));
        }
        let reg =
            plan(&doc, root, &roots.claude_root, prior, true, true)?.expect("explicit opt-in");
        if prior != Some(&reg) {
            install.settings_claim.sidebar = Some(reg.clone());
            install.write(root)?;
        }
        activate(roots, &doc, &reg)?;
        return Ok(status(true, ""));
    }
    Ok(status(enabled, reason))
}

pub(crate) fn run(action: Action) -> ExitCode {
    match super::resolve_roots()
        .map_err(InstallError::runtime)
        .and_then(|roots| manage(&roots, action))
    {
        Ok(result) => {
            println!("{result}");
            ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("remy-cc sidebar: {error}");
            ExitCode::from(1)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserves_empty_missing_and_user_entries_even_after_a_duplicate_is_added() {
        let dir = tempfile::tempdir().unwrap();
        for original in [
            json!({"env":{}}),
            json!({"env":{(KEY):""}}),
            json!({"env":{(KEY):format!("one{SEPARATOR}{SEPARATOR}two")}}),
        ] {
            let mut doc = original.clone();
            let reg = plan(&doc, dir.path(), dir.path(), None, true, true)
                .unwrap()
                .unwrap();
            add(&mut doc, &reg).unwrap();
            let active = doc.clone();
            add(&mut doc, &reg).unwrap();
            assert_eq!(doc, active);
            let mut duplicate = doc.clone();
            duplicate["env"][KEY] = json!(format!(
                "{}{SEPARATOR}{}",
                dirs(&doc).unwrap().unwrap(),
                reg.path
            ));
            assert!(verify(&duplicate, dir.path(), &reg).is_err());
            remove(&mut duplicate, dir.path(), &reg).unwrap();
            assert_eq!(duplicate, active);
            remove(&mut doc, dir.path(), &reg).unwrap();
            assert_eq!(doc, original);
        }
    }

    #[test]
    fn never_adopts_an_existing_registration_or_ignores_a_named_plugin() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        let existing = json!({"env":{(KEY):format!("{}/",directory(root).unwrap())}});
        assert!(plan(&existing, root, root, None, false, true).is_err());
        assert!(plan(&existing, root, root, None, true, true).is_err());
        let other = root.join("personal build");
        storage::atomic_write_json(
            &other.join(".claude-plugin/plugin.json"),
            &json!({"name":"session-sidebar"}),
        )
        .unwrap();
        for conflict in [
            json!({"env":{(KEY):other}}),
            json!({"enabledPlugins":{"session-sidebar@external":true}}),
        ] {
            assert!(plan(&conflict, root, root, None, false, true)
                .unwrap()
                .is_none());
            assert!(plan(&conflict, root, root, None, true, true).is_err());
        }
        assert!(plan(&json!({"env":{(KEY):42}}), root, root, None, true, true).is_err());
    }

    #[test]
    fn aliases_do_not_silently_activate_and_other_manifests_win_over_folder_names() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path();
        let path = root.join("mods/../mods/session-sidebar");
        assert!(plan(&json!({"env":{(KEY):path}}), root, root, None, false, true).is_err());
        let other = root.join("personal/session-sidebar");
        storage::atomic_write_json(
            &other.join(".claude-plugin/plugin.json"),
            &json!({"name":"notes"}),
        )
        .unwrap();
        assert!(!other_sidebar(other.to_str().unwrap()));
        let unusual = root.join(format!("a{SEPARATOR}b"));
        let doc = json!({"env":{(KEY):"another"}});
        assert_eq!(plan(&doc, &unusual, root, None, false, true).unwrap(), None);
        assert!(plan(&doc, &unusual, root, None, true, true).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn symlink_to_existing_prefix_is_a_collision_before_payload_exists() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path();
        std::os::unix::fs::symlink(root, root.join("alias")).unwrap();
        let doc = json!({"env":{(KEY):root.join("alias").join(DIR)}});
        assert!(plan(&doc, root, root, None, false, true).is_err());
    }

    #[test]
    fn stale_claim_does_not_remove_foreign_paths_or_overwrite_an_edit() {
        let dir = tempfile::tempdir().unwrap();
        let roots = Roots {
            claude_root: dir.path().join("claude"),
            remy_root: dir.path().join("remy"),
        };
        let initial = json!({"env":{}});
        let reg = plan(
            &initial,
            &roots.remy_root,
            &roots.claude_root,
            None,
            true,
            true,
        )
        .unwrap()
        .unwrap();
        let current = json!({"env":{(KEY):"outside"},"theme":"light"});
        let file = roots.claude_root.join("settings.json");
        storage::atomic_write_json(&file, &current).unwrap();
        assert!(activate(&roots, &initial, &reg).is_err());
        let mut after = ops::load_settings(&file).unwrap();
        remove(&mut after, &roots.remy_root, &reg).unwrap();
        assert_eq!(current, after);
    }
}
