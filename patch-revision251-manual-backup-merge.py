from pathlib import Path
import json
import sys

root = Path(sys.argv[1])

def read(path):
    return (root / path).read_text(encoding="utf-8")

def write(path, body):
    (root / path).write_text(body, encoding="utf-8", newline="\n")

# Manual update is an explicit save, so it must include the entire app, not only the
# WebView that happened to host SettingsPanel. Keep durable per-slot prompt data last
# in the merge so a stale localStorage mirror can never replace a newer native tab body.
rust_path = "src-tauri/src/lib.rs"
rust = read(rust_path)
function_start = rust.find("fn update_recovery_backup(")
function_end = rust.find("\n#[cfg", function_start)
if function_start < 0 or function_end < 0:
    raise RuntimeError("Revision251 cannot locate the native manual recovery-write function.")
function = rust[function_start:function_end]
old = """    let conn=state.db.lock().map_err(|e|e.to_string())?;
    let mut backup=backup_from(&conn,&state.data_dir)?;
    drop(conn);
    backup.ui_state=Some(ui_state);"""
new = """    let conn=state.db.lock().map_err(|e|e.to_string())?;
    let mut backup=backup_from(&conn,&state.data_dir)?;
    drop(conn);
    let mut complete_ui_state=staged_recovery_ui_state(
        &state.data_dir,
        &directory,
        &directory.join("LotPrompt-Recovery.json"),
    )?;
    merge_recovery_ui_state(&mut complete_ui_state,ui_state);
    // The native, per-slot prompt/tab body is authoritative over localStorage mirrors.
    merge_durable_private_editor_states(&state.data_dir,&mut complete_ui_state)?;
    backup.ui_state=Some(complete_ui_state);"""
if function.count(old) != 1:
    raise RuntimeError(f"Revision251 expected one manual backup UI-state assignment, found {function.count(old)}.")
function = function.replace(old, new, 1)
rust = rust[:function_start] + function + rust[function_end:]
write(rust_path, rust)

# The generated CSS in Revision250 used .library-shell, which is not the actual wrapper
# in the reconstructed Library UI (.app-shell). Target the real controls and all pointer
# states explicitly so hover brightness cannot remain stuck on either one.
css_path = "src/app.css"
css = read(css_path)
css += r"""

/* Revision251: use the actual app wrapper and match adjacent Library toolbar buttons. */
.app-shell button[aria-label="保管庫で一括登録"],
.app-shell button[aria-label="保管庫で一括登録"]:hover,
.app-shell button[aria-label="保管庫で一括登録"]:focus,
.app-shell button[aria-label="保管庫で一括登録"]:focus-visible,
.app-shell button[aria-label="保管庫で一括登録"]:active,
.app-shell .library-controls button.editor-open,
.app-shell .library-controls button.editor-open:hover,
.app-shell .library-controls button.editor-open:focus,
.app-shell .library-controls button.editor-open:focus-visible,
.app-shell .library-controls button.editor-open:active {
  color: #c4ccd8 !important;
  background: #1e232b !important;
  background-color: #1e232b !important;
  background-image: none !important;
  border-color: var(--border) !important;
  box-shadow: none !important;
  filter: none !important;
  opacity: 1 !important;
  text-shadow: none !important;
  transform: none !important;
}
"""
write(css_path, css)

# Keep a durable static contract in the generated app and execute it in CI.
test_path = root / "scripts" / "check-revision251-manual-backup-merge.mjs"
test_path.write_text(r'''import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const rust = readFileSync("src-tauri/src/lib.rs", "utf8");
const updateStart = rust.indexOf("fn update_recovery_backup(");
const updateEnd = rust.indexOf("\n#[cfg", updateStart);
assert.ok(updateStart >= 0 && updateEnd > updateStart, "native manual backup writer exists");
const update = rust.slice(updateStart, updateEnd);
assert.ok(update.includes("staged_recovery_ui_state("), "manual update merges staged snapshots from all windows");
assert.ok(update.includes("merge_recovery_ui_state(&mut complete_ui_state,ui_state)"), "current window's latest UI state is included");
assert.ok(update.includes("merge_durable_private_editor_states(&state.data_dir,&mut complete_ui_state)?"), "native per-slot tab bodies override stale UI mirrors");
assert.ok(update.includes("backup.ui_state=Some(complete_ui_state)"), "complete app UI state is persisted in the backup");
assert.ok(
  update.indexOf("merge_recovery_ui_state(&mut complete_ui_state,ui_state)") <
    update.indexOf("merge_durable_private_editor_states(&state.data_dir,&mut complete_ui_state)?"),
  "durable private prompt/tab bodies must win over any stale localStorage mirror"
);

const recovery = readFileSync("src/lib/recoveryBackup.ts", "utf8");
const closeHandler = recovery.slice(
  recovery.indexOf("export function startAutomaticRecoveryBackup()"),
);
assert.ok(closeHandler.includes("saveRecoveryUiStateForWindowClose(currentWindow.label)"), "individual windows stage their own UI snapshot");
assert.ok(!closeHandler.includes("updateRecoveryBackup(true)"), "individual window close must not overwrite the rolling backup");
assert.ok(recovery.includes("LotPrompt-Recovery.json") && recovery.includes("RunEvent::Exit"), "shutdown policy is documented in source");

const editor = readFileSync("src/lib/Editor.svelte", "utf8");
const library = readFileSync("src/lib/Library.svelte", "utf8");
const panel = readFileSync("src/lib/SettingsPanel.svelte", "utf8");
const flow = readFileSync("src/lib/backupRestoreFlow.js", "utf8");
assert.ok(editor.includes("onUndoRestore={undoLastBackupRestore}"), "Editor SettingsPanel uses the real undo handler");
assert.ok(library.includes("onUndoRestore={undoLastBackupRestore}"), "Library SettingsPanel uses the real undo handler");
assert.ok(panel.includes("beginUndoRestoreConfirmation"), "undo button opens the shared confirmation");
assert.ok(panel.includes("beginBackupRestoreConfirmation"), "restore button opens the shared confirmation");
assert.ok(panel.includes("cancelBackupRestoreConfirmation"), "Cancel is wired to the no-mutation branch");
assert.ok(panel.includes("confirmBackupRestoreAction"), "Confirm is wired to the one mutation branch");
assert.ok(flow.includes("if (confirmed !== true) return false;"), "cancel never invokes restore or undo");
assert.ok(!/window\.confirm/.test(
  editor.slice(editor.indexOf("onImport={async(sourcePath:string)=>{"), editor.indexOf("onUndoRestore={undoLastBackupRestore}")),
), "Editor restore callback has no second native confirm dialog");
assert.ok(!/window\.confirm/.test(
  library.slice(library.indexOf("async function importBackup(sourcePath:string)"), library.indexOf("async function undoLastBackupRestore()")),
), "Library restore callback has no second native confirm dialog");

const css = readFileSync("src/app.css", "utf8");
assert.ok(css.includes('.app-shell .library-controls button.editor-open'), "dark rule targets the actual Library wrapper");
assert.ok(css.includes('button[aria-label="保管庫で一括登録"]:focus-visible'), "bulk-register control is dark in focused/hover states");
console.log("Revision251 manual backup merge, real Undo wiring, single confirmation gate, and dark-control selector checks passed.");
''', encoding="utf-8");

pkg_path = "package.json"
pkg = json.loads(read(pkg_path))
scripts = pkg.setdefault("scripts", {})
scripts["check:revision251-manual-backup-merge"] = "node scripts/check-revision251-manual-backup-merge.mjs"
write(pkg_path, json.dumps(pkg, ensure_ascii=False, indent=2) + "\n")
print("Revision251 manual backup merge and regression checks applied.")
