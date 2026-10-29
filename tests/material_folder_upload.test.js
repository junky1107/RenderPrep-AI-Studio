const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const modulePath = path.resolve(__dirname, "../app/static/studio/material-folder-upload.js");
assert.ok(fs.existsSync(modulePath), "browser folder selection needs a dedicated upload flow");
const { scanSelectedFiles } = require(modulePath);
const appSource = fs.readFileSync(path.resolve(__dirname, "../app/static/app.js"), "utf8");

class FakeFormData {
  entries = [];
  append(...args) { this.entries.push(args); }
}

test("selected browser folder files are uploaded with their relative paths", async () => {
  const valid = { name: "wood.jpg", type: "image/jpeg", webkitRelativePath: "sample/21006/wood.jpg" };
  const unsupported = { name: "notes.txt", type: "text/plain", webkitRelativePath: "sample/21006/notes.txt" };
  let request;
  const result = await scanSelectedFiles([valid, unsupported], {
    FormDataCtor: FakeFormData,
    fetchImpl: async (url, options) => {
      request = { url, options };
      return { ok: true, json: async () => ({ success: true, materials: [{ display_code: "21006" }] }) };
    },
  });

  assert.equal(request.url, "/api/material/scan-browser-folder");
  assert.equal(request.options.method, "POST");
  assert.equal(request.options.headers, undefined);
  assert.deepEqual(request.options.body.entries, [
    ["folder_name", "sample"],
    ["relative_paths_json", '["sample/21006/wood.jpg"]'],
    ["files", valid, "wood.jpg"],
  ]);
  assert.equal(result.materials[0].display_code, "21006");
});

test("folder selection rejects missing relative paths instead of scanning the stale path field", async () => {
  await assert.rejects(
    scanSelectedFiles([{ name: "wood.jpg", type: "image/jpeg", webkitRelativePath: "" }], {
      FormDataCtor: FakeFormData,
      fetchImpl: async () => { throw new Error("must not post"); },
    }),
    /relative folder paths/,
  );
});

test("the browser folder picker submits its selected files instead of rescanning the old path field", () => {
  const match = appSource.match(/(?:async )?function handleBrowserFolderPick\(e\) \{[\s\S]*?\n\}/);
  assert.ok(match, "browser folder picker handler exists");
  assert.match(match[0], /MaterialFolderUpload\.scanSelectedFiles\(supportedFiles\)/);
  assert.doesNotMatch(match[0], /scanMaterialFolderAction\(/);
});
