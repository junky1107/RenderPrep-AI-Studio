const assert = require("assert");
const { MaterialDocumentPersistence, mergeScannedMaterials } = require("../app/static/studio/material-persistence.js");

function createMemoryStorage() {
  const values = new Map();
  return {
    get length() { return values.size; },
    key(index) { return Array.from(values.keys())[index] ?? null; },
    getItem(key) { return values.has(String(key)) ? values.get(String(key)) : null; },
    setItem(key, value) { values.set(String(key), String(value)); },
    removeItem(key) { values.delete(String(key)); },
    keys() { return Array.from(values.keys()); },
  };
}

async function testSavesLatestDocumentAndAdvancesItsRevision() {
  const calls = [];
  const storage = createMemoryStorage();
  const client = new MaterialDocumentPersistence(async (url, options) => {
    calls.push({ url, body: JSON.parse(options.body) });
    return {
      ok: true,
      json: async () => ({ document: { ...calls[calls.length - 1].body.document, revision: 1 } }),
    };
  }, { debounceMs: 10000, storage });
  const material = { id: "wood-1", revision: 0, params: { level: 0.0, texture_scale: 2.2 } };

  client.schedule(material);
  material.params.roughness = 0.35;
  client.schedule(material);
  await client.flushAll();

  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].url, "/api/material/documents/wood-1");
  assert.strictEqual(calls[0].body.expected_revision, 0);
  assert.strictEqual(calls[0].body.document.params.level, 0.0);
  assert.strictEqual(calls[0].body.document.params.roughness, 0.35);
  assert.strictEqual(material.revision, 1);
  assert.strictEqual(storage.keys().length, 0);
}

function testMergesPersistedMapsAndParametersWithoutChangingRowSelection() {
  const scanned = [{
    id: "wood-1",
    selected: true,
    base_color: { path: "newly-scanned.jpg" },
    params: { roughness: 0.3 },
  }];
  const saved = [{
    id: "wood-1",
    revision: 4,
    base_color: { path: "user-selected.jpg" },
    bump: { path: "height.png" },
    params: { roughness: 0.0, ior: 1.52 },
  }];

  const [merged] = mergeScannedMaterials(scanned, saved);

  assert.strictEqual(merged.selected, true);
  assert.strictEqual(merged.revision, 4);
  assert.strictEqual(merged.base_color.path, "user-selected.jpg");
  assert.strictEqual(merged.bump.path, "height.png");
  assert.strictEqual(merged.params.roughness, 0.0);
  assert.strictEqual(merged.params.ior, 1.52);
  assert.strictEqual(merged.params.bump_distance_mm, 0.8);
}

function testNewProductMaterialsUseTheNewDistanceWhileExistingMaterialsKeepLegacyDistance() {
  const fresh = { id: "fresh", params: { roughness: 0.4 } };
  const legacy = { id: "legacy", params: { roughness: 0.4 } };
  const merged = mergeScannedMaterials(
    [fresh, legacy],
    [{ id: "legacy", params: { roughness: 0.4 } }],
    { defaultBumpDistanceMm: 0.4 },
  );

  assert.strictEqual(merged[0].params.bump_distance_mm, 0.4);
  assert.strictEqual(merged[1].params.bump_distance_mm, 0.8);
}

async function testRevisionConflictStopsAutomaticOverwrite() {
  let attempts = 0;
  const conflicts = [];
  const client = new MaterialDocumentPersistence(async () => {
    attempts += 1;
    return { ok: false, status: 409, json: async () => ({ detail: { current_revision: 2 } }) };
  }, { debounceMs: 10000, onConflict: (material, detail) => conflicts.push([material.id, detail.current_revision]) });
  const material = { id: "wood-1", revision: 1, params: { roughness: 0.3 } };

  client.schedule(material);
  await client.flushAll();
  client.schedule(material);
  await client.flushAll();

  assert.strictEqual(attempts, 1);
  assert.deepStrictEqual(conflicts, [["wood-1", 2]]);
}

async function testServerRebaseClearsConflictAndAllowsSavingAgainstNewRevision() {
  const calls = [];
  let first = true;
  const client = new MaterialDocumentPersistence(async (_url, options) => {
    const body = JSON.parse(options.body);
    calls.push(body);
    if (first) {
      first = false;
      return { ok: false, status: 409, json: async () => ({ detail: { current_revision: 4 } }) };
    }
    return {
      ok: true,
      json: async () => ({ document: { ...body.document, revision: 5 } }),
    };
  }, { debounceMs: 10000 });
  const stale = { id: "wood-1", revision: 3, params: { roughness: 0.3 } };

  client.schedule(stale);
  await client.flushAll();
  const refreshed = { id: "wood-1", revision: 4, params: { roughness: 0.5 } };
  await client.rebaseFromServer([refreshed]);
  refreshed.params.roughness = 0.7;
  assert.strictEqual(client.schedule(refreshed), true);
  await client.flushAll();

  assert.strictEqual(calls.length, 2);
  assert.strictEqual(calls[1].expected_revision, 4);
  assert.strictEqual(calls[1].document.params.roughness, 0.7);
  assert.strictEqual(refreshed.revision, 5);
}

async function testFlushAllSerializesPendingSavesToRespectKeepaliveQuota() {
  const calls = [];
  const finishRequests = [];
  let activeRequests = 0;
  let maxActiveRequests = 0;
  const client = new MaterialDocumentPersistence(async (_url, options) => {
    const body = JSON.parse(options.body);
    calls.push({ body, keepalive: options.keepalive });
    activeRequests += 1;
    maxActiveRequests = Math.max(maxActiveRequests, activeRequests);
    const request = new Promise((resolve) => {
      finishRequests.push(() => resolve({
        ok: true,
        json: async () => ({ document: { ...body.document, revision: body.expected_revision + 1 } }),
      }));
    });
    return request.finally(() => { activeRequests -= 1; });
  }, { debounceMs: 10000 });
  const first = { id: "wood-a", revision: 0, params: { roughness: 0.2 } };
  const second = { id: "wood-b", revision: 2, params: { roughness: 0.8 } };
  client.schedule(first);
  client.schedule(second);

  const flush = client.flushAll();
  await new Promise((resolve) => setImmediate(resolve));
  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].keepalive, true);
  finishRequests[0]();
  await new Promise((resolve) => setImmediate(resolve));
  assert.strictEqual(calls.length, 2);
  assert.strictEqual(calls[1].keepalive, true);
  finishRequests[1]();
  await flush;
  assert.strictEqual(maxActiveRequests, 1);
  assert.strictEqual(first.revision, 1);
  assert.strictEqual(second.revision, 3);
}

async function testPendingDraftSurvivesNetworkFailureAndRestoresAgainstMatchingRevision() {
  const storage = createMemoryStorage();
  const original = { id: "wood-recovery", revision: 2, params: { roughness: 0.8 } };
  const interrupted = new MaterialDocumentPersistence(async () => {
    throw new TypeError("request aborted during page close");
  }, { debounceMs: 10000, storage });

  interrupted.schedule(original);
  assert.strictEqual(storage.keys().length, 1);
  await interrupted.flushAll();
  assert.strictEqual(storage.keys().length, 1);

  const calls = [];
  const reopened = new MaterialDocumentPersistence(async (_url, options) => {
    const body = JSON.parse(options.body);
    calls.push(body);
    return {
      ok: true,
      json: async () => ({ document: { ...body.document, revision: body.expected_revision + 1 } }),
    };
  }, { debounceMs: 10000, storage });
  const serverDocument = { id: "wood-recovery", revision: 2, params: { roughness: 0.2 } };

  const result = await reopened.restorePendingDrafts([serverDocument]);
  assert.deepStrictEqual(result, { restored: 1, conflicts: 0 });
  assert.strictEqual(serverDocument.params.roughness, 0.8);
  await reopened.flushAll();

  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].expected_revision, 2);
  assert.strictEqual(calls[0].document.params.roughness, 0.8);
  assert.strictEqual(storage.keys().length, 0);
}

async function testLegacyDraftMovesToTheNewSourceIdentityWithoutLosingEdits() {
  const storage = createMemoryStorage();
  const oldDocument = { id: "21386", revision: 7, custom_name: "Gỗ đã sửa", params: { roughness: 0.8 } };
  const interrupted = new MaterialDocumentPersistence(async () => {
    throw new TypeError("request interrupted");
  }, { debounceMs: 10000, storage });
  interrupted.schedule(oldDocument);
  await interrupted.flushAll();

  const calls = [];
  const reopened = new MaterialDocumentPersistence(async (_url, options) => {
    const body = JSON.parse(options.body);
    calls.push(body);
    return { ok: true, json: async () => ({ document: { ...body.document, revision: 2 } }) };
  }, { debounceMs: 10000, storage });
  const source = {
    version: 1,
    collection_id: "a".repeat(16),
    material_key: "21386--new-key",
    root_name: "Wood",
    relative_dir: "21386",
    display_code: "21386",
    origin_status: "known",
    legacy_document_id: "21386",
    legacy_revision: 7,
  };
  const serverDocument = {
    id: source.material_key,
    source,
    display_code: "21386",
    revision: 1,
    schema_version: 3,
    custom_name: "Gỗ cũ",
    params: { roughness: 0.3 },
  };

  const restored = await reopened.restorePendingDrafts([serverDocument]);
  await reopened.flushAll();

  assert.deepStrictEqual(restored, { restored: 1, conflicts: 0 });
  assert.strictEqual(serverDocument.id, source.material_key);
  assert.strictEqual(serverDocument.custom_name, "Gỗ đã sửa");
  assert.strictEqual(serverDocument.params.roughness, 0.8);
  assert.strictEqual(calls[0].expected_revision, 1);
  assert.strictEqual(calls[0].document.id, source.material_key);
  assert.strictEqual(storage.keys().length, 0);
}

async function testLargeDocumentDoesNotUseKeepaliveBodyBudget() {
  let keepalive;
  const client = new MaterialDocumentPersistence(async (_url, options) => {
    keepalive = options.keepalive;
    const body = JSON.parse(options.body);
    return {
      ok: true,
      json: async () => ({ document: { ...body.document, revision: 1 } }),
    };
  }, { debounceMs: 10000, storage: createMemoryStorage() });
  const material = { id: "wood-large", revision: 0, notes: "x".repeat(70 * 1024), params: { roughness: 0.3 } };

  client.schedule(material);
  await client.flushAll();

  assert.strictEqual(keepalive, false);
  assert.strictEqual(material.revision, 1);
}

async function testFlushWaitsForQueuedEditAndSavesItWithTheNextRevision() {
  const calls = [];
  let finishFirstRequest;
  const client = new MaterialDocumentPersistence(async (_url, options) => {
    const body = JSON.parse(options.body);
    calls.push(body);
    if (calls.length === 1) {
      return new Promise((resolve) => {
        finishFirstRequest = () => resolve({
          ok: true,
          json: async () => ({ document: { ...body.document, revision: 1 } }),
        });
      });
    }
    return {
      ok: true,
      json: async () => ({ document: { ...body.document, revision: 2 } }),
    };
  }, { debounceMs: 10000 });
  const material = { id: "wood-2", revision: 0, params: { roughness: 0.2 } };

  client.schedule(material);
  const flush = client.flushAll();
  await Promise.resolve();
  material.params.roughness = 0.8;
  client.schedule(material);
  finishFirstRequest();
  await flush;

  assert.strictEqual(calls.length, 2);
  assert.strictEqual(calls[0].expected_revision, 0);
  assert.strictEqual(calls[1].expected_revision, 1);
  assert.strictEqual(calls[1].document.params.roughness, 0.8);
  assert.strictEqual(material.revision, 2);
}

(async () => {
  await testSavesLatestDocumentAndAdvancesItsRevision();
  testMergesPersistedMapsAndParametersWithoutChangingRowSelection();
  testNewProductMaterialsUseTheNewDistanceWhileExistingMaterialsKeepLegacyDistance();
  await testRevisionConflictStopsAutomaticOverwrite();
  await testServerRebaseClearsConflictAndAllowsSavingAgainstNewRevision();
  await testFlushAllSerializesPendingSavesToRespectKeepaliveQuota();
  await testPendingDraftSurvivesNetworkFailureAndRestoresAgainstMatchingRevision();
  await testLegacyDraftMovesToTheNewSourceIdentityWithoutLosingEdits();
  await testLargeDocumentDoesNotUseKeepaliveBodyBudget();
  await testFlushWaitsForQueuedEditAndSavesItWithTheNextRevision();
  process.stdout.write("Material document persistence tests passed.\n");
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exitCode = 1;
});
