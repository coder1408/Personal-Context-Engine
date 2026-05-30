// Context Engine — VS Code activity collector.
//
// Logs which files you open/save and which workspace you're in by appending one
// JSON object per line to a JSONL file. It deliberately does NOT write to the
// SQLite database directly: a single Python ingester owns the DB, which avoids
// write-lock contention between two processes. Events are debounced and noisy
// paths are skipped, so this stays cheap and low-signal-free.

import * as vscode from "vscode";
import * as fs from "fs";
import * as path from "path";
import * as os from "os";

type CEEvent = {
  ts: number;
  kind: "open" | "save" | "workspace";
  file?: string;
  language?: string;
  workspace?: string;
};

let jsonlPath = "";
let enabled = true;
// Debounce repeated opens of the same file (editors fire these in bursts).
const lastLogged = new Map<string, number>();
const DEBOUNCE_MS = 30_000;

function resolveJsonlPath(): string {
  const configured = vscode.workspace
    .getConfiguration("contextEngine")
    .get<string>("jsonlPath");
  if (configured && configured.trim()) {
    return configured.trim();
  }
  // Fall back to <first-workspace-folder>/data/vscode_events.jsonl
  const folders = vscode.workspace.workspaceFolders;
  if (folders && folders.length > 0) {
    return path.join(folders[0].uri.fsPath, "data", "vscode_events.jsonl");
  }
  return path.join(os.homedir(), ".context-engine", "vscode_events.jsonl");
}

function shouldSkip(filePath: string): boolean {
  // Skip churn and non-user files: vcs internals, deps, build output, scratch.
  return /(\/\.git\/|\/node_modules\/|\/out\/|\/dist\/|\/__pycache__\/|\/\.venv\/|^untitled|\/\.vscode\/)/.test(
    filePath
  );
}

function append(event: CEEvent): void {
  if (!enabled || !jsonlPath) {
    return;
  }
  try {
    fs.mkdirSync(path.dirname(jsonlPath), { recursive: true });
    fs.appendFile(jsonlPath, JSON.stringify(event) + "\n", () => {
      /* fire-and-forget; never surface IO errors to the editor */
    });
  } catch {
    /* ignore */
  }
}

function logFile(kind: "open" | "save", doc: vscode.TextDocument): void {
  if (doc.uri.scheme !== "file") {
    return;
  }
  const file = doc.uri.fsPath;
  if (shouldSkip(file)) {
    return;
  }
  const now = Date.now();
  const key = `${kind}:${file}`;
  const prev = lastLogged.get(key) ?? 0;
  if (now - prev < DEBOUNCE_MS) {
    return;
  }
  lastLogged.set(key, now);
  append({ ts: now / 1000, kind, file, language: doc.languageId });
}

export function activate(context: vscode.ExtensionContext): void {
  jsonlPath = resolveJsonlPath();
  enabled = vscode.workspace
    .getConfiguration("contextEngine")
    .get<boolean>("enabled", true);

  // Record which project the user opened.
  const folders = vscode.workspace.workspaceFolders;
  if (folders && folders.length > 0) {
    append({
      ts: Date.now() / 1000,
      kind: "workspace",
      workspace: folders[0].uri.fsPath,
    });
  }

  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((doc) => logFile("open", doc)),
    vscode.workspace.onDidSaveTextDocument((doc) => logFile("save", doc)),
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (e.affectsConfiguration("contextEngine")) {
        jsonlPath = resolveJsonlPath();
        enabled = vscode.workspace
          .getConfiguration("contextEngine")
          .get<boolean>("enabled", true);
      }
    })
  );
}

export function deactivate(): void {
  /* nothing to clean up */
}
