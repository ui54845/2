from pathlib import Path
import json
import re
import sys
import tomllib

root = Path(sys.argv[1])
version = "0.3.218"

def read(rel):
    return (root / rel).read_text(encoding="utf-8")

def write(rel, source):
    (root / rel).write_text(source, encoding="utf-8", newline="\n")

def replace_once(source, old, new, label):
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: expected exactly one anchor, found {count}")
    return source.replace(old, new, 1)

# A restore action must be gated by an explicit button in one custom confirmation
# modal. Cancel never invokes the native import command.
flow = r'''/** Execute a backup action only after the explicit confirmation button was chosen. */
export async function executeConfirmedBackupAction({ action, confirmed, sourcePath, onRestore, onUndo }) {
  if (confirmed !== true) return false;
  if (action === 'restore') {
    if (typeof sourcePath !== 'string' || !sourcePath.trim()) throw new Error('復元元のバックアップファイルが選択されていません');
    await onRestore(sourcePath);
    return true;
  }
  if (action === 'undo') {
    await onUndo();
    return true;
  }
  throw new Error('不明なバックアップ操作です');
}
'''
write("src/lib/backupRestoreFlow.js", flow)

panel = read("src/lib/SettingsPanel.svelte")
panel = replace_once(
    panel,
    "  import { updateRecoveryBackup } from './recoveryBackup';",
    "  import { updateRecoveryBackup } from './recoveryBackup';\n  import { executeConfirmedBackupAction } from './backupRestoreFlow.js';",
    "import the tested explicit-confirmation transaction gate",
)
panel = replace_once(
    panel,
    "  export let onImport: () => void = () => {};\nexport let onUndoRestore: () => void = () => {};",
    "  export let onImport: (sourcePath: string) => Promise<void> | void = async () => {};\n  export let onUndoRestore: () => Promise<void> | void = async () => {};",
    "make import accept the selected source and preserve the undo callback in every SettingsPanel instance",
)
panel = replace_once(
    panel,
    "  let recoveryBackupBusy = false;",
    """  let recoveryBackupBusy = false;
  let recoveryBackupStatus = '';
  let backupRestoreConfirmOpen = false;
  let backupRestoreConfirmBusy = false;
  let backupRestoreAction: 'restore' | 'undo' | null = null;
  let backupRestoreSourcePath: string | null = null;""",
    "add live backup-write status and one shared explicit restore/undo confirmation modal",
)
# Replace backup target selection/update logic so a false native return is reported, not treated as success.
panel = replace_once(
    panel,
    """      const saved=await call<string|null>('set_recovery_backup_directory',{directory});
      if(settings)settings={...settings,recoveryBackupDirectory:saved};
      await updateRecoveryBackup(true);
      error='';""",
    """      const saved=await call<string|null>('set_recovery_backup_directory',{directory});
      if(!saved)throw new Error('保存先フォルダを設定できませんでした');
      if(settings)settings={...settings,recoveryBackupDirectory:saved};
      recoveryBackupStatus='保存先を設定しました。バックアップ本体はアプリ全体の終了時、または「今すぐ更新」で保存されます。';
      error='';""",
    "directory selection must not silently overwrite the recovery backup or misreport a false write",
)
panel = replace_once(
    panel,
    """  async function writeRecoveryBackupNow(){
    try{recoveryBackupBusy=true;await updateRecoveryBackup(true);error='';}
    catch(e){error=`復旧ファイルを更新できませんでした: ${e}`;}
    finally{recoveryBackupBusy=false;}
  }""",
    """  async function writeRecoveryBackupNow(){
    try{
      recoveryBackupBusy=true;
      recoveryBackupStatus='';
      const written=await updateRecoveryBackup(true);
      if(written!==true)throw new Error('保存処理が完了したことを確認できませんでした。保存先と権限を確認してください');
      recoveryBackupStatus=`バックアップを更新しました（${new Date().toLocaleString()}）`;
      error='';
    }catch(e){error=`復旧ファイルを更新できませんでした: ${e}`;recoveryBackupStatus='';}
    finally{recoveryBackupBusy=false;}
  }""",
    "verify updateRecoveryBackup's boolean instead of displaying a false success",
)
# Add the single confirmation modal controller after the manual update handler.
insert = """\n  async function beginBackupRestoreConfirmation(){
    if(backupRestoreConfirmBusy||backupRestoreConfirmOpen)return;
    if(!isNativeApp()){error='バックアップ復元はWindowsデスクトップ版で利用できます';return;}
    try{
      const path=await openDialog({multiple:false,directory:false,filters:[{name:'JSON Backup',extensions:['json']}]});
      if(typeof path!=='string'||!path.trim())return;
      backupRestoreSourcePath=path;
      backupRestoreAction='restore';
      backupRestoreConfirmOpen=true;
      error='';
    }catch(e){error=`バックアップファイルを選択できませんでした: ${e}`;}
  }
  function beginUndoRestoreConfirmation(){
    if(backupRestoreConfirmBusy||backupRestoreConfirmOpen)return;
    backupRestoreSourcePath=null;
    backupRestoreAction='undo';
    backupRestoreConfirmOpen=true;
    error='';
  }
  async function cancelBackupRestoreConfirmation(){
    if(backupRestoreConfirmBusy)return;
    await executeConfirmedBackupAction({action:backupRestoreAction??'restore',confirmed:false,sourcePath:backupRestoreSourcePath,onRestore:onImport,onUndo:onUndoRestore});
    backupRestoreConfirmOpen=false;
    backupRestoreAction=null;
    backupRestoreSourcePath=null;
  }
  async function confirmBackupRestoreAction(){
    if(backupRestoreConfirmBusy||!backupRestoreAction)return;
    backupRestoreConfirmBusy=true;
    try{
      await executeConfirmedBackupAction({action:backupRestoreAction,confirmed:true,sourcePath:backupRestoreSourcePath,onRestore:onImport,onUndo:onUndoRestore});
      backupRestoreConfirmOpen=false;
      backupRestoreAction=null;
      backupRestoreSourcePath=null;
    }catch(e){error=`バックアップ操作に失敗しました: ${e}`;}
    finally{backupRestoreConfirmBusy=false;}
  }
"""
panel = replace_once(panel, "\n  async function load(){", insert + "\n  async function load(){", "add one explicit confirmation entry point before any mutation")
panel = replace_once(
    panel,
    "<div class=\"recovery-backup-heading\">自動復旧バックアップ <span>ウィンドウ終了時に更新</span></div>",
    "<div class=\"recovery-backup-heading\">自動復旧バックアップ <span>アプリ全体の終了時に更新</span></div>",
    "make the displayed backup schedule match the user-requested whole-application exit behavior",
)
panel = replace_once(
    panel,
    "<p>更新前の正常なファイルは同じフォルダの LotPrompt-Recovery.previous.json に保持します。</p>",
    "<p>自動更新はアプリ全体の終了時のみです。個別ウィンドウを閉じてもバックアップ本体は更新しません。更新前の正常なファイルは LotPrompt-Recovery.previous.json に保持します。</p>",
    "state precisely when the rolling backup file changes",
)
panel = replace_once(
    panel,
    "<p>保存先フォルダを一度指定すると、読み込んだパーツ・完成品・下書き・設定・ペイン／タブなどの画面状態をまとめた復旧ファイルを自動更新します。</p>",
    "<p>保存先を指定すると、アプリ全体の終了時にパーツ・完成品・下書き・設定・入力ウィンドウの状態をまとめて保存します。「今すぐ更新」では任意の時点で保存できます。</p>",
    "remove the misleading implication that every window close rewrites the external backup",
)
panel = replace_once(
    panel,
    "<div class=\"recovery-backup-actions\"><button class=\"secondary-button\" disabled={recoveryBackupBusy} onclick={()=>void chooseRecoveryBackupDirectory()}>保存先を変更</button><button class=\"secondary-button\" disabled={recoveryBackupBusy} onclick={()=>void writeRecoveryBackupNow()}>今すぐ更新</button><button class=\"secondary-button\" disabled={recoveryBackupBusy} onclick={()=>void disableRecoveryBackup()}>自動更新を停止</button></div>",
    "<div class=\"recovery-backup-actions\"><button class=\"secondary-button\" disabled={recoveryBackupBusy} onclick={()=>void chooseRecoveryBackupDirectory()}>保存先を変更</button><button class=\"secondary-button\" disabled={recoveryBackupBusy} onclick={()=>void writeRecoveryBackupNow()}>今すぐ更新</button><button class=\"secondary-button\" disabled={recoveryBackupBusy} onclick={()=>void disableRecoveryBackup()}>自動更新を停止</button></div>{#if recoveryBackupStatus}<div class=\"recovery-backup-status\" role=\"status\">{recoveryBackupStatus}</div>{/if}",
    "show success only after a confirmed native write",
)
panel = replace_once(
    panel,
    "<button class=\"secondary-button\" disabled={recoveryBackupBusy} onclick={()=>void chooseRecoveryBackupDirectory()}><Icon name=\"folder-open\" size={14}/> 復旧ファイルの保存先を選択</button>",
    "<button class=\"secondary-button\" disabled={recoveryBackupBusy} onclick={()=>void chooseRecoveryBackupDirectory()}><Icon name=\"folder-open\" size={14}/> 復旧ファイルの保存先を選択</button>{#if recoveryBackupStatus}<div class=\"recovery-backup-status\" role=\"status\">{recoveryBackupStatus}</div>{/if}",
    "report initial recovery-folder selection without silently writing the backup",
)
panel = replace_once(
    panel,
    "<div class=\"backup-buttons\"><button class=\"secondary-button\" onclick={onExport} data-tooltip=\"設定・ライブラリ・画面状態のバックアップJSONを書き出す\"><Icon name=\"external\" size={14}/> JSONバックアップを書き出す</button><button class=\"secondary-button\" onclick={onImport} data-tooltip=\"バックアップJSONからデータを復元する\"><Icon name=\"refresh\" size={14}/> JSONバックアップを復元</button>\n<button type=\"button\" class=\"backup-restore-undo\" onclick={onUndoRestore}>直前の復元を取り消す</button>\n</div>",
    "<div class=\"backup-buttons\"><button class=\"secondary-button\" onclick={onExport} data-tooltip=\"設定・ライブラリ・画面状態のバックアップJSONを書き出す\"><Icon name=\"external\" size={14}/> JSONバックアップを書き出す</button><button class=\"secondary-button\" onclick={()=>void beginBackupRestoreConfirmation()} data-tooltip=\"バックアップJSONを選択し、確認後に復元する\"><Icon name=\"refresh\" size={14}/> JSONバックアップを復元</button><button type=\"button\" class=\"backup-restore-undo\" disabled={backupRestoreConfirmBusy} onclick={beginUndoRestoreConfirmation}>直前の復元を取り消す</button></div>",
    "route both buttons through the single shared pre-mutation modal and remove the silent no-op path",
)
# Insert overlay as a sibling of the Settings dialog, but inside the backdrop.
modal = r'''
  {#if backupRestoreConfirmOpen}
    <div class="backup-restore-confirm-backdrop" role="presentation">
      <div class="dialog backup-restore-confirm-dialog" role="dialog" aria-modal="true" aria-label={backupRestoreAction==='undo'?'直前の復元を取り消す確認':'バックアップ復元の確認'}>
        <div class="dialog-head"><div><div class="eyebrow">BACKUP RESTORE</div><h2>{backupRestoreAction==='undo'?'直前の復元を取り消しますか？':'バックアップを復元しますか？'}</h2></div></div>
        <p>{backupRestoreAction==='undo'?'復元直前に自動作成した安全バックアップから内容を戻します。':'選択したJSONの内容にデータを置き換えます。［キャンセル］ではデータや設定を変更しません。'}</p>
        {#if backupRestoreAction==='restore' && backupRestoreSourcePath}<div class="backup-restore-source" title={backupRestoreSourcePath}>{backupRestoreSourcePath}</div>{/if}
        <div class="dialog-actions"><button class="secondary-button" disabled={backupRestoreConfirmBusy} onclick={()=>void cancelBackupRestoreConfirmation()}>キャンセル</button><button class="primary-button" disabled={backupRestoreConfirmBusy} onclick={()=>void confirmBackupRestoreAction()}>{backupRestoreConfirmBusy?'処理中…':backupRestoreAction==='undo'?'取り消す':'復元する'}</button></div>
      </div>
    </div>
  {/if}
'''
needle = "\n</div>\n"
last = panel.rfind(needle)
if last < 0:
    raise RuntimeError("Could not locate SettingsPanel root close for the confirmation overlay.")
panel = panel[:last] + "\n" + modal + panel[last:]
write("src/lib/SettingsPanel.svelte", panel)

# Make the shared confirmation decision testable independently of any browser API.

# Editor: remove confirmation/picker from the mutating handler. The SettingsPanel must
# pass a path only after the user pressed its explicit Restore button.
editor = read("src/lib/Editor.svelte")
if "import { captureRecoveryUiState, restoreRecoveryUiState, startAutomaticRecoveryBackup, updateRecoveryBackup } from './recoveryBackup';" not in editor:
    raise RuntimeError("Editor recovery import changed; review before changing close-time behavior.")
editor = replace_once(
    editor,
    "import { captureRecoveryUiState, restoreRecoveryUiState, startAutomaticRecoveryBackup, updateRecoveryBackup } from './recoveryBackup';",
    "import { captureRecoveryUiState, restoreRecoveryUiState, saveRecoveryUiStateForWindowClose, startAutomaticRecoveryBackup } from './recoveryBackup';",
    "stop rewriting the external rolling recovery file when an individual Editor closes",
)
editor = replace_once(
    editor,
    """      const yes = window.confirm('直前のバックアップ復元を取り消し、復元する直前のプロンプト・パーツ等に戻します。現在の内容も次の取り消し用バックアップとして保存されます。実行しますか？');
      if (!yes) return;
      const restoredUiState = await call<Record<string, string> | null>('import_backup', {
        source,
        currentUiState: captureRecoveryUiState()
      });
      if (!restoredUiState) { notify('復元取り消し用のデータを読み込めませんでした'); return; }
      const recoveryWritten = await call<boolean>('update_recovery_backup', { uiState: restoredUiState, force: true });
      if (recoveryWritten !== true) throw new Error('復元後の最新バックアップ更新が確認できませんでした');
      await emit('backup-restore-committed', { uiState: restoredUiState });""",
    """      const latestSettings = await call<AppSettings>('get_app_settings', {});
      settings = latestSettings;
      const contentOnly = latestSettings.editorMiniMode?.[physicalWindowLabel] === true;
      const restoredUiState = await call<Record<string, string> | null>('import_backup', {
        source,
        currentUiState: captureRecoveryUiState(),
        contentOnly
      });
      if (!restoredUiState) { notify('復元取り消し用のデータを読み込めませんでした'); return; }
      await emit('backup-restore-committed', { uiState: restoredUiState, contentOnly });""",
    "route undo through content-only native restore when invoked from a mini-mode physical window and keep the rolling backup unchanged",
)
# The event is asynchronous so it can read the actual native mini-mode map for this physical window.
editor = replace_once(
    editor,
    """      listen<{uiState?:Record<string,string>|null}>('backup-restore-committed',event=>{
        const uiState=event.payload?.uiState;
        const isMiniModeWindow=(settings?.editorMiniMode as Record<string,boolean>|undefined)?.[activeWindowLabel]===true;
         try{if(uiState&&!isMiniModeWindow)restoreRecoveryUiState(uiState);}
        catch(error){console.error('[LotPrompt] Could not mirror committed restore UI state',error);}
        finally{window.location.reload();}
      })""",
    """      listen<{uiState?:Record<string,string>|null;contentOnly?:boolean}>('backup-restore-committed',async event=>{
        const payload=event.payload;
        try{
          const currentSettings=await call<AppSettings>('get_app_settings',{}).catch(()=>settings);
          if(currentSettings)settings=currentSettings;
          const isMiniModeWindow=currentSettings?.editorMiniMode?.[physicalWindowLabel]===true;
          if(payload?.uiState&&payload.contentOnly!==true&&!isMiniModeWindow)restoreRecoveryUiState(payload.uiState);
        }catch(error){console.error('[LotPrompt] Could not mirror committed restore UI state',error);}
        finally{window.location.reload();}
      })""",
    "test the physical window's mode from fresh native settings; content-only restore never imports presentation state into any WebView",
)
# Remove the obsolete event listener that could reload from an old, non-transactional event.
editor = replace_once(
    editor,
    """        unRestored=await subscribe('backup-restored',async(payload:{uiState?:Record<string,string>|null})=>{
          if(!alive||backupRestoreInProgress)return;
          if(payload?.uiState&&restoreRecoveryUiState(payload.uiState)){window.location.reload();return;}
          await cancelPendingPersistAndWait();await loadDraft();await refreshReferenceData();settings=await call<AppSettings>('get_app_settings').catch(()=>settings);syncEditorWindowPreferences(settings);positiveIssues=[];negativeIssues=[];clearPromptHistory();
        });
""",
    "",
    "remove the deprecated pre-commit restore listener; all consumers now listen only for backup-restore-committed",
)
# Parent onImport no longer opens the picker or asks window.confirm; this handler is called only by modal confirmation.
old_import = """} onImport={async()=>{
    if(settingsBackupRestoreInProgress)return;
    settingsBackupRestoreInProgress=true;
    let nativeRestoreLockHeld=false;
    try{
      if(!isNativeApp()){notify('復元はデスクトップ版で利用できます');return;}
      const lockAcquired=await call<boolean>('try_begin_backup_restore',{});
      if(!lockAcquired)return;
      nativeRestoreLockHeld=true;
      const path=await open({multiple:false,directory:false,filters:[{name:'JSON Backup',extensions:['json']}]});
      if(typeof path!=='string')return;
      const yes=window.confirm('現在のデータを選択したバックアップで置き換えます。復元しますか？');
      if(!yes)return;
      const restoredUiState=await call<Record<string,string>|null>('import_backup',{source:path,currentUiState:captureRecoveryUiState()});
      if(!restoredUiState){notify('復元結果を取得できませんでした');return;}
      await call<boolean>('update_recovery_backup',{uiState:restoredUiState,force:true});
      await emit('backup-restore-committed',{uiState:restoredUiState});
    }catch(e){notify('復元に失敗しました: '+String(e));}
    finally{
      settingsBackupRestoreInProgress=false;
      if(nativeRestoreLockHeld)await call('end_backup_restore',{}).catch(()=>undefined);
    }
  }} onUndoRestore={undoLastBackupRestore} />{/if}"""
new_import = """} onImport={async(sourcePath:string)=>{
    if(settingsBackupRestoreInProgress)return;
    settingsBackupRestoreInProgress=true;
    let nativeRestoreLockHeld=false;
    try{
      if(!isNativeApp()){notify('復元はデスクトップ版で利用できます');return;}
      const lockAcquired=await call<boolean>('try_begin_backup_restore',{});
      if(!lockAcquired)return;
      nativeRestoreLockHeld=true;
      const latestSettings=await call<AppSettings>('get_app_settings',{});
      settings=latestSettings;
      const contentOnly=latestSettings.editorMiniMode?.[physicalWindowLabel]===true;
      const restoredUiState=await call<Record<string,string>|null>('import_backup',{source:sourcePath,currentUiState:captureRecoveryUiState(),contentOnly});
      if(!restoredUiState)throw new Error('復元結果を取得できませんでした');
      await emit('backup-restore-committed',{uiState:restoredUiState,contentOnly});
    }catch(e){notify('復元に失敗しました: '+String(e));throw e;}
    finally{
      settingsBackupRestoreInProgress=false;
      if(nativeRestoreLockHeld)await call('end_backup_restore',{}).catch(()=>undefined);
    }
  }} onUndoRestore={undoLastBackupRestore} />{/if}"""
editor = replace_once(editor, old_import, new_import, "accept only the file path emitted from the explicit SettingsPanel confirmation button")
# Replace close-time backup writes with per-WebView UI-state staging (not external backup updates).
old_close_backup = "try{await updateRecoveryBackup(true);}catch(backupError){notify('終了時の復旧ファイル更新に失敗しました: '+backupError);}"
new_close_backup = "try{await saveRecoveryUiStateForWindowClose(physicalWindowLabel);}catch(stateError){console.error('[LotPrompt] Could not stage UI state for whole-app shutdown backup',stateError);}"
if editor.count(old_close_backup) != 2:
    raise RuntimeError(f"Expected two known Editor close-time rolling backup writes, found {editor.count(old_close_backup)}")
editor = editor.replace(old_close_backup, new_close_backup, 2)
write("src/lib/Editor.svelte", editor)

# Library: connect Undo to an actual native undo transaction, and remove its separate confirm path.
library = read("src/lib/Library.svelte")
library = replace_once(
    library,
    "import { captureRecoveryUiState, restoreRecoveryUiState, startAutomaticRecoveryBackup, updateRecoveryBackup } from './recoveryBackup';",
    "import { captureRecoveryUiState, restoreRecoveryUiState, saveRecoveryUiStateForWindowClose, startAutomaticRecoveryBackup } from './recoveryBackup';",
    "remove rolling backup writes from individual Library closure while keeping UI-state staging",
)
library = replace_once(
    library,
    """  async function importBackup() {
    if(backupRestoreInProgress)return;
    backupRestoreInProgress=true;
    let nativeRestoreLockHeld=false;
    try {
      if(!isNativeApp()){notify('バックアップ復元はWindowsデスクトップ版で利用できます');return;}
      const lockAcquired=await call<boolean>('try_begin_backup_restore',{});
      if(!lockAcquired)return;
      nativeRestoreLockHeld=true;
      const path=await open({multiple:false,directory:false,filters:[{name:'JSON Backup',extensions:['json']}]});
      if(typeof path!=='string')return;
      // The only confirmation: before import_backup performs any destructive change.
      const yes=window.confirm('現在の保管庫データを、選択したバックアップの内容に置き換えます。先に現在のデータをバックアップすることをおすすめします。復元しますか？');
      if(!yes)return;
      const restoredUiState=await call<Record<string,string>|null>('import_backup',{source:path,currentUiState:captureRecoveryUiState()});
      if(!restoredUiState){notify('復元結果を取得できませんでした');return;}
      await call<boolean>('update_recovery_backup',{uiState:restoredUiState,force:true});
      await emit('backup-restore-committed',{uiState:restoredUiState});
    }catch(e){notify('復元に失敗しました: '+String(e));}
    finally{
      backupRestoreInProgress=false;
      if(nativeRestoreLockHeld)await call('end_backup_restore',{}).catch(()=>undefined);
    }
  }""",
    """  async function importBackup(sourcePath:string) {
    if(backupRestoreInProgress)return;
    backupRestoreInProgress=true;
    let nativeRestoreLockHeld=false;
    try {
      if(!isNativeApp()){notify('バックアップ復元はWindowsデスクトップ版で利用できます');return;}
      if(!sourcePath.trim())throw new Error('復元元ファイルが指定されていません');
      const lockAcquired=await call<boolean>('try_begin_backup_restore',{});
      if(!lockAcquired)throw new Error('別のバックアップ操作が実行中です');
      nativeRestoreLockHeld=true;
      const restoredUiState=await call<Record<string,string>|null>('import_backup',{source:sourcePath,currentUiState:captureRecoveryUiState(),contentOnly:false});
      if(!restoredUiState)throw new Error('復元結果を取得できませんでした');
      await emit('backup-restore-committed',{uiState:restoredUiState,contentOnly:false});
    }catch(e){notify('復元に失敗しました: '+String(e));throw e;}
    finally{
      backupRestoreInProgress=false;
      if(nativeRestoreLockHeld)await call('end_backup_restore',{}).catch(()=>undefined);
    }
  }

  async function undoLastBackupRestore(){
    if(backupRestoreInProgress)return;
    backupRestoreInProgress=true;
    let nativeRestoreLockHeld=false;
    try{
      if(!isNativeApp())throw new Error('復元の取り消しはWindowsデスクトップ版で利用できます');
      const lockAcquired=await call<boolean>('try_begin_backup_restore',{});
      if(!lockAcquired)throw new Error('別のバックアップ操作が実行中です');
      nativeRestoreLockHeld=true;
      const source=await call<string|null>('get_latest_pre_restore_backup_path',{});
      if(!source)throw new Error('復元直前の安全バックアップがありません');
      const restoredUiState=await call<Record<string,string>|null>('import_backup',{source,currentUiState:captureRecoveryUiState(),contentOnly:false});
      if(!restoredUiState)throw new Error('復元取り消し用のデータを読み込めませんでした');
      await emit('backup-restore-committed',{uiState:restoredUiState,contentOnly:false});
    }catch(e){notify('バックアップ復元の取り消しに失敗しました: '+String(e));throw e;}
    finally{
      backupRestoreInProgress=false;
      if(nativeRestoreLockHeld)await call('end_backup_restore',{}).catch(()=>undefined);
    }
  }""",
    "implement confirmed Library restore and make the visible undo button execute the actual native restore transaction",
)
library = replace_once(
    library,
    "subscribe('backup-restore-committed',(payload:{uiState?:Record<string,string>|null})=>{if(payload?.uiState)restoreRecoveryUiState(payload.uiState);window.location.reload();}),",
    "subscribe('backup-restore-committed',(payload:{uiState?:Record<string,string>|null;contentOnly?:boolean})=>{if(payload?.uiState&&payload.contentOnly!==true)restoreRecoveryUiState(payload.uiState);window.location.reload();}),",
    "never apply imported layout state when the restore was requested in content-only mode",
)
library = replace_once(
    library,
    "try{await updateRecoveryBackup(true);}catch(backupError){notify('終了時の復旧ファイル更新に失敗しました: '+backupError);}",
    "try{await saveRecoveryUiStateForWindowClose(win.label);}catch(stateError){console.error('[LotPrompt] Could not stage Library UI state for whole-app shutdown backup',stateError);}",
    "stage Library UI state without updating the external backup when just this window closes",
)
library = replace_once(
    library,
    "<SettingsPanel onClose={()=>settingsOpen=false} onExport={exportBackup} onImport={importBackup} />",
    "<SettingsPanel onClose={()=>settingsOpen=false} onExport={exportBackup} onImport={importBackup} onUndoRestore={undoLastBackupRestore} />",
    "connect the Library SettingsPanel Undo button to its real transaction handler",
)
write("src/lib/Library.svelte", library)

# The close hook now stages UI state only; external backup files are not touched until
# whole-app Exit or an explicit '今すぐ更新'.
recovery = read("src/lib/recoveryBackup.ts")
start = recovery.find("/**\n * Refresh the rolling latest recovery file before a native window is allowed to\n * close.")
if start < 0:
    raise RuntimeError("Could not locate close-time recovery handler to change it into per-window UI staging.")
new_tail = r'''/** Save this WebView's latest UI keys to internal app-data staging, not the external backup file. */
export async function saveRecoveryUiStateForWindowClose(windowLabel?: string): Promise<void> {
  if (!isNativeApp()) return;
  const label = windowLabel ?? getCurrentWindow().label;
  const saved = await call<boolean>('save_recovery_ui_state', {
    windowLabel: label,
    uiState: captureRecoveryUiState()
  });
  if (saved !== true) throw new Error('UI state staging did not confirm a completed write');
}

/**
 * On a native OS close (Alt+F4/titlebar), stage this WebView's UI state, then close.
 * This does NOT touch LotPrompt-Recovery.json. The native process refreshes and archives
 * the full recovery snapshot exactly once from RunEvent::Exit.
 */
export function startAutomaticRecoveryBackup(): () => void {
  if (!isNativeApp()) return () => {};
  let disposed = false;
  let closing = false;
  let allowCloseAfterUiStage = false;
  let unlisten: (() => void) | undefined;
  const currentWindow = getCurrentWindow();
  void currentWindow.onCloseRequested(async (event) => {
    if (allowCloseAfterUiStage) {
      allowCloseAfterUiStage = false;
      return;
    }
    if (disposed || closing) return;
    event.preventDefault();
    closing = true;
    try {
      await saveRecoveryUiStateForWindowClose(currentWindow.label);
    } catch (error) {
      // Current prompt tabs are also stored in native per-slot files; a staging failure
      // must not trap the user in an uncloseable window or show a second confirmation.
      console.error('[LotPrompt] Could not stage UI state for whole-app shutdown backup', error);
    }
    allowCloseAfterUiStage = true;
    try {
      await currentWindow.close();
    } catch (error) {
      allowCloseAfterUiStage = false;
      closing = false;
      console.error('[LotPrompt] Could not close the window after staging UI state', error);
    }
  }).then((stop) => {
    if (disposed) stop();
    else unlisten = stop;
  }).catch(() => {});
  return () => {
    disposed = true;
    unlisten?.();
  };
}
'''
recovery = recovery[:start] + new_tail
write("src/lib/recoveryBackup.ts", recovery)

# Rust: contentOnly preserves all live settings/presentation, but still imports all data
# and durable per-slot prompt state. Returning None for a backup without uiState previously
# left the UI uncommitted after the database had already been mutated; fallback to current UI.
rust = read("src-tauri/src/lib.rs")
rust = replace_once(
    rust,
    "fn import_backup(app:AppHandle,state:State<'_,AppState>,source:String,current_ui_state:BTreeMap<String,String>)->Result<Option<BTreeMap<String,String>>,String>{",
    "fn import_backup(app:AppHandle,state:State<'_,AppState>,source:String,current_ui_state:BTreeMap<String,String>,content_only:bool)->Result<Option<BTreeMap<String,String>>,String>{",
    "add an explicit native content-only mode to backup restore",
)
rust = replace_once(
    rust,
    "current.ui_state=Some(current_ui_state);",
    "let mut safe_current_ui_state=current_ui_state.clone();\n    merge_durable_private_editor_states(&state.data_dir,&mut safe_current_ui_state)?;\n    current.ui_state=Some(safe_current_ui_state.clone());",
    "include durable current tab bodies in the pre-restore safety snapshot so Undo always captures all logical slots",
)
rust = replace_once(
    rust,
    "fs::write(&safety_path,current_json).map_err(|e|format!(\"復元前の安全バックアップを作成できません: {e}\"))?;",
    "write_file_atomically(&safety_path,&current_json).map_err(|e|format!(\"復元前の安全バックアップを作成できません: {e}\"))?;",
    "write the restore-undo source atomically before any destructive database change",
)
rust = replace_once(
    rust,
    """    let current_settings=read_settings(&state.data_dir);
    let mut restored_settings=b.settings.clone();
    // Window mode is not prompt content. Keep the installed layout mode mapping,
    // especially mini-vs-regular assignments, rather than importing another window's display mode.
    restored_settings.recovery_backup_directory=current_settings.recovery_backup_directory;
    restored_settings.editor_mini_mode=current_settings.editor_mini_mode;
    write_settings(&state.data_dir,&restored_settings)?;""",
    """    let current_settings=read_settings(&state.data_dir);
    let mut restored_settings=if content_only { current_settings.clone() } else { b.settings.clone() };
    // A content-only restore (invoked in a Mini window) must never import any presentation
    // preferences. A normal restore also preserves the physical Mini-vs-regular assignment.
    if !content_only {
        restored_settings.recovery_backup_directory=current_settings.recovery_backup_directory;
        restored_settings.editor_mini_mode=current_settings.editor_mini_mode;
    }
    write_settings(&state.data_dir,&restored_settings)?;""",
    "preserve all current settings/layout when Mini requests content-only restore",
)
rust = replace_once(
    rust,
    """    let restored_ui_state=b.ui_state.clone();
    emit_library(&app);
    emit_draft(&app);
    // Return state to the initiating flow; do not broadcast a partially committed restore.
    Ok(restored_ui_state)""",
    """    let restored_ui_state=if content_only { safe_current_ui_state } else { b.ui_state.clone().unwrap_or(safe_current_ui_state) };
    emit_library(&app);
    emit_draft(&app);
    // The source backup is read-only; no recovery-file refresh occurs here. The live app
    // backup is written only on whole-app Exit or explicit user request.
    Ok(Some(restored_ui_state))""",
    "return an applicable UI map after database commit without overwriting the selected or rolling source backup",
)
# Replace whole-app shutdown archival with a fresh snapshot plus numbered history rotation.
archive_start = rust.find("/// Archive the rolling recovery JSON once, at whole-application shutdown.")
archive_end = rust.find("\n#[cfg(test)]\nmod recovery_version_history_tests", archive_start)
if archive_start < 0 or archive_end < 0:
    raise RuntimeError("Could not locate recovery archive function and its tests.")
new_archive = r'''fn valid_recovery_backup_body(body: &str) -> Option<Backup> {
    let backup = serde_json::from_str::<Backup>(body).ok()?;
    if backup.format_version != 1 && backup.format_version != 2 { return None; }
    Some(backup)
}

fn merge_recovery_ui_state(target: &mut BTreeMap<String, String>, source: BTreeMap<String, String>) {
    target.extend(source);
}

fn merge_durable_private_editor_states(data_dir: &Path, target: &mut BTreeMap<String, String>) -> Result<(), String> {
    let private_directory = data_dir.join("editor-private-state");
    let entries = match fs::read_dir(&private_directory) {
        Ok(entries) => entries,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(()),
        Err(error) => return Err(format!("保存済み入力ウィンドウ状態を一覧できません: {error}")),
    };
    for entry in entries {
        let entry = entry.map_err(|error| error.to_string())?;
        if !entry.file_type().map_err(|error| error.to_string())?.is_file() { continue; }
        if entry.path().extension().and_then(|extension| extension.to_str()) != Some("json") { continue; }
        let label = match entry.path().file_stem().and_then(|stem| stem.to_str()) { Some(value) if !value.is_empty() => value, _ => continue };
        let body = match fs::read_to_string(entry.path()) { Ok(body) if valid_private_editor_state_json(&body) => body, _ => continue };
        target.insert(format!("lot-prompt-private-editor-v1:{label}"), body);
    }
    Ok(())
}

fn staged_recovery_ui_state(data_dir: &Path, directory: &Path, latest_path: &Path) -> Result<BTreeMap<String, String>, String> {
    let previous_path = directory.join("LotPrompt-Recovery.previous.json");
    let mut sources: Vec<(std::time::SystemTime, PathBuf, BTreeMap<String, String>)> = Vec::new();
    for candidate in [latest_path.to_path_buf(), previous_path] {
        if let Ok(body) = fs::read_to_string(&candidate) {
            if let Some(backup) = valid_recovery_backup_body(&body) {
                if let Some(ui_state) = backup.ui_state {
                    let modified = fs::metadata(&candidate).and_then(|metadata| metadata.modified()).unwrap_or(std::time::UNIX_EPOCH);
                    sources.push((modified, candidate, ui_state));
                }
            }
        }
    }
    let staged_directory = data_dir.join("recovery-ui-state");
    if let Ok(entries) = fs::read_dir(&staged_directory) {
        for entry in entries {
            let entry = entry.map_err(|error| error.to_string())?;
            if !entry.file_type().map_err(|error| error.to_string())?.is_file() { continue; }
            if entry.path().extension().and_then(|extension| extension.to_str()) != Some("json") { continue; }
            let body = match fs::read_to_string(entry.path()) { Ok(body) => body, Err(_) => continue };
            let ui_state = match serde_json::from_str::<BTreeMap<String, String>>(&body) { Ok(state) => state, Err(_) => continue };
            let modified = entry.metadata().and_then(|metadata| metadata.modified()).unwrap_or(std::time::UNIX_EPOCH);
            sources.push((modified, entry.path(), ui_state));
        }
    }
    sources.sort_by(|left, right| left.0.cmp(&right.0).then_with(|| left.1.cmp(&right.1)));
    let mut merged = BTreeMap::new();
    for (_, _, snapshot) in sources { merge_recovery_ui_state(&mut merged, snapshot); }

    // The current durable per-slot Editor state is the authority for prompt/tab bodies.
    // Overlay it even when the latest JSON/UI mirror was older than the most recent edit.
    merge_durable_private_editor_states(data_dir, &mut merged)?;
    Ok(merged)
}

/// Create a fresh backup from current native data exactly once at whole-app exit, then
/// archive that exact final state. Closing an individual WebView never overwrites it.
fn archive_recovery_snapshot_on_exit(app: &tauri::AppHandle) -> Result<(), String> {
    let state = app.state::<AppState>();
    let _recovery_guard = state.recovery_backup_lock.lock().map_err(|error| error.to_string())?;
    let _settings_guard = state.settings_lock.lock().map_err(|error| error.to_string())?;
    let settings = read_settings(&state.data_dir);
    let Some(directory) = settings.recovery_backup_directory.as_deref() else { return Ok(()); };
    let directory = PathBuf::from(directory);
    fs::create_dir_all(&directory).map_err(|error| format!("復旧ファイルの保存先を作成できません: {error}"))?;
    let latest_path = directory.join("LotPrompt-Recovery.json");
    let previous_path = directory.join("LotPrompt-Recovery.previous.json");
    let old_latest_body = fs::read_to_string(&latest_path).ok();
    let ui_state = staged_recovery_ui_state(&state.data_dir, &directory, &latest_path)?;
    let conn = state.db.lock().map_err(|error| error.to_string())?;
    let mut final_backup = backup_from(&conn, &state.data_dir)?;
    drop(conn);
    final_backup.ui_state = Some(ui_state);
    let final_body = serde_json::to_string_pretty(&final_backup).map_err(|error| error.to_string())?;

    if let Some(old_body) = old_latest_body.as_deref() {
        if old_body != final_body && valid_recovery_backup_body(old_body).is_some_and(|backup| backup.ui_state.is_some()) {
            write_file_atomically(&previous_path, old_body)?;
        }
    }
    // A missing or corrupt latest file is replaced only after the current DB-backed snapshot
    // has been fully assembled; it never blocks the creation of the exit snapshot.
    write_file_atomically(&latest_path, &final_body)?;

    let mut versions: Vec<(u64, PathBuf)> = Vec::new();
    for entry in fs::read_dir(&directory).map_err(|error| error.to_string())? {
        let entry = entry.map_err(|error| error.to_string())?;
        if !entry.file_type().map_err(|error| error.to_string())?.is_file() { continue; }
        let name = entry.file_name().to_string_lossy().into_owned();
        if let Some(version) = recovery_version_number_from_name(&name) { versions.push((version, entry.path())); }
    }
    let latest_version = versions.iter().map(|(version, _)| *version).max().unwrap_or(0);
    let next_version = latest_version.checked_add(1).ok_or_else(|| "復旧データのバージョン番号が上限に達しました".to_string())?;
    let version_path = directory.join(format!("LotPrompt-Recovery.ver{next_version}.json"));
    write_file_atomically(&version_path, &final_body)?;
    versions.push((next_version, version_path));
    for obsolete_path in recovery_versions_to_remove(versions) {
        if obsolete_path.exists() { fs::remove_file(&obsolete_path).map_err(|error| format!("古い復旧バージョンを整理できません: {error}"))?; }
    }
    Ok(())
}
'''
rust = rust[:archive_start] + new_archive + rust[archive_end:]
# Add safe per-WebView staging command near the recovery commands.
staging_command = r'''
#[tauri::command]
fn save_recovery_ui_state(state: State<'_, AppState>, window_label: String, ui_state: BTreeMap<String, String>) -> Result<bool, String> {
    if window_label.is_empty() || window_label.len() > 80 || !window_label.chars().all(|character| character.is_ascii_alphanumeric() || character == '-' || character == '_') {
        return Err("UI状態の保存対象ウィンドウ名が不正です".into());
    }
    let directory = state.data_dir.join("recovery-ui-state");
    fs::create_dir_all(&directory).map_err(|error| format!("終了時バックアップ用UI状態の保存先を作成できません: {error}"))?;
    let body = serde_json::to_string_pretty(&ui_state).map_err(|error| error.to_string())?;
    write_file_atomically(&directory.join(format!("{window_label}.json")), &body)?;
    Ok(true)
}

'''
rust = replace_once(
    rust,
    "#[tauri::command]\nfn update_recovery_backup(state:State<'_,AppState>,ui_state:BTreeMap<String,String>,force:bool)->Result<bool,String>{",
    staging_command + "#[tauri::command]\nfn update_recovery_backup(state:State<'_,AppState>,ui_state:BTreeMap<String,String>,force:bool)->Result<bool,String>{",
    "persist per-WebView UI staging independently from the user-selected rolling backup file",
)
rust = replace_once(
    rust,
    "update_recovery_backup,get_latest_pre_restore_backup_path",
    "update_recovery_backup,get_latest_pre_restore_backup_path,save_recovery_ui_state",
    "register the new close-state staging command",
)
# Add focused Rust behavior tests without removing the inherited history retention tests.
rust_tests = r'''
#[cfg(test)]
mod recovery_ui_state_merge_tests {
    use super::merge_recovery_ui_state;
    use std::collections::BTreeMap;

    #[test]
    fn different_window_snapshots_merge_without_discarding_other_slot_keys() {
        let mut merged = BTreeMap::from([
            ("editor-1-positive".to_string(), "old".to_string()),
        ]);
        merge_recovery_ui_state(&mut merged, BTreeMap::from([
            ("editor-6-positive".to_string(), "window-six".to_string()),
            ("editor-1-positive".to_string(), "newer".to_string()),
        ]));
        assert_eq!(merged.get("editor-1-positive").map(String::as_str), Some("newer"));
        assert_eq!(merged.get("editor-6-positive").map(String::as_str), Some("window-six"));
    }

    #[test]
    fn later_window_snapshot_updates_only_matching_keys() {
        let mut merged = BTreeMap::from([
            ("shared-key".to_string(), "old".to_string()),
            ("slot-six".to_string(), "six".to_string()),
        ]);
        merge_recovery_ui_state(&mut merged, BTreeMap::from([
            ("shared-key".to_string(), "new".to_string()),
        ]));
        assert_eq!(merged.get("shared-key").map(String::as_str), Some("new"));
        assert_eq!(merged.get("slot-six").map(String::as_str), Some("six"));
    }
}
'''
rust += "\n" + rust_tests
write("src-tauri/src/lib.rs", rust)

# Explicit dark resting/hover/focus/active colors with no brightness/filter/transform
# inheritance. This deliberately targets the real buttons and out-specifies the lime action rule.
css = read("src/app.css")
css += r'''

/* Revision250: the two reported controls stay neutral dark in every pointer/focus state. */
.app-shell button.set-panel-import,
.app-shell button.set-panel-import:hover,
.app-shell button.set-panel-import:focus,
.app-shell button.set-panel-import:focus-visible,
.app-shell button.set-panel-import:active,
.app-shell button.set-panel-import:not(:hover),
.library-shell .library-controls button.editor-open,
.library-shell .library-controls button.editor-open:hover,
.library-shell .library-controls button.editor-open:focus,
.library-shell .library-controls button.editor-open:focus-visible,
.library-shell .library-controls button.editor-open:active,
.library-shell .library-controls button.editor-open:not(:hover) {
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
.recovery-backup-status { color: #9ccf76; font-size: 10px; line-height: 1.45; overflow-wrap: anywhere; }
.backup-restore-confirm-backdrop {
  position: fixed; inset: 0; z-index: 9999; display: grid; place-items: center;
  padding: 16px; background: rgba(0,0,0,.78);
}
.backup-restore-confirm-dialog { width: min(430px, calc(100vw - 32px)); max-height: min(80vh, 620px); overflow: auto; }
.backup-restore-confirm-dialog > p { color: #c4ccd8; font-size: 12px; line-height: 1.6; margin: 12px 0; }
.backup-restore-source { color: #8f9cad; background: #12161c; border: 1px solid var(--border); border-radius: 5px; font-size: 10px; padding: 7px; overflow-wrap: anywhere; max-height: 96px; overflow: auto; }
.backup-restore-confirm-dialog .dialog-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 18px; }
'''
write("src/app.css", css)

# Update package/tool metadata consistently and create an executable behavioral gate.
pkg = json.loads(read("package.json"))
if pkg.get("version") != "0.3.217":
    raise RuntimeError(f"Expected Revision249 package version 0.3.217, got {pkg.get('version')!r}")
pkg["version"] = version
pkg.setdefault("scripts", {})["check:revision250-backup-restore-exit-snapshot"] = "node scripts/check-revision250-backup-restore-exit-snapshot.mjs"
write("package.json", json.dumps(pkg, ensure_ascii=False, indent=2) + "\n")
lock = json.loads(read("package-lock.json"))
lock["version"] = version
if isinstance(lock.get("packages"), dict) and isinstance(lock["packages"].get(""), dict):
    lock["packages"][""]["version"] = version
write("package-lock.json", json.dumps(lock, ensure_ascii=False, indent=2) + "\n")
tauri_path = root / "src-tauri/tauri.conf.json"
tauri = json.loads(read("src-tauri/tauri.conf.json"))
if tauri.get("version") != "0.3.217":
    raise RuntimeError(f"Expected Revision249 Tauri version 0.3.217, got {tauri.get('version')!r}")
tauri["version"] = version
write("src-tauri/tauri.conf.json", json.dumps(tauri, ensure_ascii=False, indent=2) + "\n")
cargo = read("src-tauri/Cargo.toml")
cargo_data = tomllib.loads(cargo)
cargo_name = cargo_data.get("package", {}).get("name")
if cargo_data.get("package", {}).get("version") != "0.3.217":
    raise RuntimeError("Cargo.toml is not at the Revision249 baseline.")
cargo, count = re.subn(r'(?m)^(\s*version\s*=\s*")0\.3\.217("\s*)$', r'\g<1>' + version + r'\2', cargo, count=1)
if count != 1: raise RuntimeError("Could not bump the root Cargo.toml version.")
write("src-tauri/Cargo.toml", cargo)
segments = re.split(r'(?m)(?=^\[\[package\]\]\s*$)', read("src-tauri/Cargo.lock"))
updated_entries = 0
for index, segment in enumerate(segments):
    if not re.search(r'(?m)^name\s*=\s*"' + re.escape(cargo_name or "") + r'"\s*$', segment): continue
    segments[index], count = re.subn(r'(?m)^version\s*=\s*"0\.3\.217"\s*$', 'version = "' + version + '"', segment, count=1)
    updated_entries += count
if updated_entries != 1: raise RuntimeError(f"Expected one root Cargo.lock package entry, updated {updated_entries}.")
write("src-tauri/Cargo.lock", "".join(segments))
for component_path in (root / "src").rglob("*.svelte"):
    source = component_path.read_text(encoding="utf-8")
    updated = source.replace("0.3.217", version)
    if updated != source: write(component_path.relative_to(root).as_posix(), updated)
for test_path in (root / "scripts").glob("*.mjs"):
    source = test_path.read_text(encoding="utf-8")
    updated = source.replace("0.3.217", version)
    updated = re.sub(r'0(\\*)\.3(\\*)\.217', lambda match: "0" + match.group(1) + ".3" + match.group(2) + ".218", updated)
    if updated != source: write(test_path.relative_to(root).as_posix(), updated)

# Behavior test invokes the exact helper used by SettingsPanel. It verifies that Cancel
# executes no importer/undo callback, Confirm executes exactly one, and errors are not swallowed.
test = r'''import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { executeConfirmedBackupAction } from '../src/lib/backupRestoreFlow.js';

const read=(path)=>readFileSync(path,'utf8');
const pkg=JSON.parse(read('package.json'));
const panel=read('src/lib/SettingsPanel.svelte');
const editor=read('src/lib/Editor.svelte');
const library=read('src/lib/Library.svelte');
const recovery=read('src/lib/recoveryBackup.ts');
const rust=read('src-tauri/src/lib.rs');
const css=read('src/app.css');
assert.equal(pkg.version,'0.3.218');
assert.equal(pkg.scripts['check:revision250-backup-restore-exit-snapshot'],'node scripts/check-revision250-backup-restore-exit-snapshot.mjs');

let imported=[]; let undone=0;
const actions={onRestore:async(path)=>{imported.push(path);},onUndo:async()=>{undone+=1;}};
const cancelled=await executeConfirmedBackupAction({action:'restore',confirmed:false,sourcePath:'C:/backup.json',...actions});
assert.equal(cancelled,false);
assert.deepEqual(imported,[],'Cancel must not invoke native backup import');
assert.equal(undone,0,'Cancel must not invoke undo');
const restored=await executeConfirmedBackupAction({action:'restore',confirmed:true,sourcePath:'C:/backup.json',...actions});
assert.equal(restored,true);
assert.deepEqual(imported,['C:/backup.json'],'Confirm must import exactly once from the selected path');
await executeConfirmedBackupAction({action:'undo',confirmed:true,sourcePath:null,...actions});
assert.equal(undone,1,'confirmed Undo must invoke its wired handler once');
await assert.rejects(()=>executeConfirmedBackupAction({action:'restore',confirmed:true,sourcePath:'',...actions}),/復元元/);
await assert.rejects(()=>executeConfirmedBackupAction({action:'restore',confirmed:true,sourcePath:'x',onRestore:async()=>{throw new Error('native failure');},onUndo:async()=>{}}),/native failure/);

assert.ok(panel.includes('executeConfirmedBackupAction({action:backupRestoreAction,confirmed:true'));
assert.ok(panel.includes('executeConfirmedBackupAction({action:backupRestoreAction??\'restore\',confirmed:false'));
assert.ok(panel.includes('onclick={()=>void beginBackupRestoreConfirmation()}'));
assert.ok(panel.includes('onclick={beginUndoRestoreConfirmation}'));
assert.ok(panel.includes('disabled={backupRestoreConfirmBusy} onclick={()=>void confirmBackupRestoreAction()}'));
assert.ok(!panel.includes('onclick={onImport}'),'the button must not call the importer before the modal');
assert.ok(!panel.includes('window.confirm'),'restore confirmation uses one explicit modal, not repeated native confirms');
assert.ok(editor.includes('onUndoRestore={undoLastBackupRestore}'));
assert.ok(library.includes('onUndoRestore={undoLastBackupRestore}'));
assert.ok(library.includes('async function undoLastBackupRestore()'));
assert.ok(editor.includes("source:sourcePath,currentUiState:captureRecoveryUiState(),contentOnly"));
assert.ok(library.includes("source:sourcePath,currentUiState:captureRecoveryUiState(),contentOnly:false"));
assert.ok(!editor.includes("call<boolean>('update_recovery_backup',{uiState:restoredUiState,force:true})"));
assert.ok(!library.includes("call<boolean>('update_recovery_backup',{uiState:restoredUiState,force:true})"));
assert.ok(recovery.includes("call<boolean>('save_recovery_ui_state'"));
assert.ok(recovery.includes('External backup file is not updated') || recovery.includes('does NOT touch LotPrompt-Recovery.json'));
assert.ok(!recovery.includes("await updateRecoveryBackup(true)"),'closing a WebView must not overwrite the selected rolling backup');
assert.ok(rust.includes('fn save_recovery_ui_state('));
assert.ok(rust.includes('fn staged_recovery_ui_state('));
assert.ok(rust.includes('fn archive_recovery_snapshot_on_exit('));
assert.ok(rust.includes('let mut final_backup = backup_from(&conn, &state.data_dir)?;'));
assert.ok(rust.includes('write_file_atomically(&latest_path, &final_body)?;'));
assert.ok(rust.includes('write_file_atomically(&version_path, &final_body)?;'));
assert.ok(rust.includes('merge_recovery_ui_state(&mut merged, snapshot)'));
assert.ok(rust.includes('fn import_backup(app:AppHandle,state:State<\'_,AppState>,source:String,current_ui_state:BTreeMap<String,String>,content_only:bool)'));
assert.ok(rust.includes('if content_only { current_settings.clone() } else { b.settings.clone() }'));
assert.ok(rust.includes('Ok(Some(restored_ui_state))'));
assert.ok(editor.includes("currentSettings?.editorMiniMode?.[physicalWindowLabel]===true"));
assert.ok(editor.includes('payload.contentOnly!==true&&!isMiniModeWindow'));
assert.ok(library.includes('payload.contentOnly!==true'));
assert.ok(!editor.includes("subscribe('backup-restored'"));
assert.ok(!editor.includes('window.confirm(\'現在のデータを選択したバックアップ'));
assert.ok(panel.includes('バックアップを更新しました（${new Date().toLocaleString()}）'));
assert.ok(panel.includes("if(written!==true)throw new Error('保存処理が完了したことを確認できませんでした"));
assert.ok(panel.includes('アプリ全体の終了時に更新'));
for (const selector of [
  '.app-shell button.set-panel-import:hover',
  '.library-shell .library-controls button.editor-open:hover',
  'background-image: none !important;',
  'transform: none !important;'
]) assert.ok(css.includes(selector),'missing neutral control state: '+selector);
console.log('Revision250 passed: Cancel does not mutate; Confirm invokes one action; Library Undo is wired; individual closes stage UI only; app Exit writes and archives a current native snapshot; Mini restore preserves presentation; manual update verifies its write.');
'''
write("scripts/check-revision250-backup-restore-exit-snapshot.mjs", test)

# Update changelog before the existing release history (preserve every inherited entry).
changelog = read("CHANGELOG.md")
entry = """## v0.3.218 — Revision250: explicit restore confirmation, working Undo, and exit-only recovery snapshots
- Replace native window.confirm in both backup-restore entry points with one shared custom modal. Selecting a JSON file only opens the modal; native import is invoked only by the explicit 「復元する」 button. 「キャンセル」 calls the transaction gate with confirmed=false and must not call import_backup or Undo.
- Wire 「直前の復元を取り消す」 in both Editor SettingsPanel and Library SettingsPanel. Keep before-restore safety snapshots collision-safe and write them atomically.
- The Library import path no longer ignores the clicked Undo button via SettingsPanel's default empty callback.
- Remove rolling external-backup writes from per-window close and from post-restore handlers. Every window only stages its UI state in app-data. On RunEvent::Exit, build a fresh backup from current native database/settings and per-slot editor state, merge per-window UI snapshots, atomically update LotPrompt-Recovery.json and archive that exact snapshot as the next numbered version. Manual 「今すぐ更新」 remains explicit.
- Treat a false write result from 「今すぐ更新」 as an error; show success only after the native command confirms the write. Choosing a recovery folder does not silently replace the current rolling backup.
- A restore started in a physical Mini window uses content_only=true. Native code preserves all current settings/layout in this mode, while still importing library records and per-slot prompt/tab bodies. Restore events carry contentOnly so no WebView applies foreign layout state in this mode; normal restores determine Mini status by physicalWindowLabel, not active content slot.
- Add the executable check:revision250-backup-restore-exit-snapshot behavior test plus Rust merge and existing four-version archive tests. Keep all Revision203–249 regression tests.

### Revision250 regression cause and prevention
- Revision249's source-string check confirmed the Editor's Undo callback but did not check the Library SettingsPanel binding. Library showed the same button with the default no-op callback. The new behavior test requires both entry points to pass a real Undo callback.
- Native confirmation strings were checked by source order only; the runtime still had duplicated handlers, a deprecated backup-restored listener, a separate close-hook confirm, and two independent pick/confirm flows. A single component owns file picking and the custom modal; the transaction helper refuses to invoke either callback unless confirmed=true. No restore handler uses window.confirm.
- Forced recovery updates after import could overwrite the exact LotPrompt-Recovery.json chosen as import source, and every WebView close rewrote the rolling backup from that one WebView's localStorage. Individual closes now save only an internal UI-state staging file. Whole-app Exit merges the staged snapshots and current native per-slot state, refreshes the rolling JSON once, and archives the same exact body.
- The prior mini-mode check indexed the mode map using activeWindowLabel (logical content) and potentially stale settings, instead of physicalWindowLabel. Mini-content-only import now preserves the full current settings and all consumers skip UI-layout replacement.
- Prevention: test cancellation/no-import, exactly-once confirmation gate, both Undo bindings, explicit write result, whole-app exit refresh/archive, per-slot merge, and physical Mini-vs-regular boundaries. Do not equate a source-string match with user-facing behavior.
"""
if "v0.3.218 — Revision250" in changelog: raise RuntimeError("Revision250 changelog entry already exists.")
write("CHANGELOG.md", entry + "\n" + changelog)
print("Revision250 applied: explicit confirmation gate, wired Undo in both panels, UI-state staging per close, fresh app-exit backup, content-only Mini restore, and behavioral tests.")
