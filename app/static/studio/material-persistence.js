(function installMaterialPersistence(root, factory) {
  const surfaceApi = typeof module !== "undefined" && module.exports
    ? require("./material-surface.js")
    : root.MaterialSurfaceState;
  const api = factory(root, surfaceApi);
  root.MaterialDocumentPersistence = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis, function createMaterialPersistenceModule(root, surfaceApi) {
  const DRAFT_STORAGE_PREFIX = "upgrade4k.material-draft.v1:";
  const MAX_KEEPALIVE_BODY_BYTES = 60 * 1024;

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function browserStorage(root) {
    try {
      return root.localStorage || null;
    } catch (_) {
      return null;
    }
  }

  function utf8ByteLength(value) {
    if (typeof TextEncoder !== "undefined") return new TextEncoder().encode(value).byteLength;
    return unescape(encodeURIComponent(value)).length;
  }

  function stableStringify(value) {
    if (Array.isArray(value)) return `[${value.map(stableStringify).join(",")}]`;
    if (value && typeof value === "object") {
      return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(",")}}`;
    }
    return JSON.stringify(value);
  }

  function mergeScannedMaterials(scannedMaterials, savedDocuments, options = {}) {
    const savedById = new Map((savedDocuments || []).map((document) => [String(document.id), document]));
    return (scannedMaterials || []).map((scanned) => {
      const saved = savedById.get(String(scanned.id));
      if (!saved) {
        const material = { ...scanned, params: { ...(scanned.params || {}) } };
        if (!Object.prototype.hasOwnProperty.call(material.params, "bump_distance_mm")) {
          const defaultDistance = Number(options.defaultBumpDistanceMm);
          material.params.bump_distance_mm = Number.isFinite(defaultDistance) && defaultDistance >= 0 && defaultDistance <= 2
            ? defaultDistance
            : 0.8;
        }
        material.surface = surfaceApi.serializeSurface(surfaceApi.resolveSurface(material, options.sharedBump || null));
        return material;
      }
      const merged = { ...scanned, ...clone(saved) };
      merged.params = { ...(scanned.params || {}), ...(saved.params || {}) };
      if (!Object.prototype.hasOwnProperty.call(saved.params || {}, "bump_distance_mm")) {
        merged.params.bump_distance_mm = 0.8;
      }
      merged.surface = surfaceApi.serializeSurface(surfaceApi.resolveSurface(merged, options.sharedBump || null));
      merged.selected = Boolean(scanned.selected);
      return merged;
    });
  }

  class MaterialDocumentPersistence {
    constructor(fetchImpl, options = {}) {
      if (typeof fetchImpl !== "function") throw new TypeError("A fetch implementation is required.");
      this.fetch = fetchImpl;
      this.debounceMs = Math.max(0, Number(options.debounceMs) || 0);
      this.onConflict = typeof options.onConflict === "function" ? options.onConflict : () => {};
      this.onError = typeof options.onError === "function" ? options.onError : () => {};
      this.onDraftError = typeof options.onDraftError === "function" ? options.onDraftError : () => {};
      this.storage = options.storage === undefined ? browserStorage(root) : options.storage;
      this.entries = new Map();
      this.requestQueue = Promise.resolve();
    }

    _draftKey(materialId) {
      return `${DRAFT_STORAGE_PREFIX}${encodeURIComponent(String(materialId))}`;
    }

    _readDraft(materialId) {
      if (!this.storage) return null;
      try {
        const raw = this.storage.getItem(this._draftKey(materialId));
        if (!raw) return null;
        const draft = JSON.parse(raw);
        if (draft?.version !== 1 || !Number.isInteger(draft.generation) || draft.generation < 1 ||
            !draft.document || draft.document.id !== materialId ||
            !Number.isInteger(draft.document.revision) || draft.document.revision < 0) {
          return null;
        }
        return draft;
      } catch (_) {
        return null;
      }
    }

    _writeDraft(entry) {
      if (!this.storage) return;
      try {
        this.storage.setItem(this._draftKey(entry.material.id), JSON.stringify({
          version: 1,
          generation: entry.generation,
          document: clone(entry.material),
        }));
      } catch (error) {
        this.onDraftError(entry.material, error);
      }
    }

    _clearDraft(materialId, generation) {
      if (!this.storage) return;
      try {
        const draft = this._readDraft(materialId);
        if (draft && draft.generation === generation) this.storage.removeItem(this._draftKey(materialId));
      } catch (error) {
        this.onDraftError({ id: materialId }, error);
      }
    }

    _enqueueRequest(request) {
      const queued = this.requestQueue.then(request, request);
      this.requestQueue = queued.then(() => undefined, () => undefined);
      return queued;
    }

    schedule(material) {
      if (!material || typeof material.id !== "string" || !material.id) return false;
      let entry = this.entries.get(material.id);
      if (!entry) {
        entry = { material, pending: false, blocked: false, timer: null, inFlight: null, generation: 0, legacyDraft: null };
        this.entries.set(material.id, entry);
      }
      entry.material = material;
      if (entry.blocked) return false;
      entry.generation += 1;
      entry.pending = true;
      this._writeDraft(entry);
      if (entry.timer !== null) clearTimeout(entry.timer);
      entry.timer = setTimeout(() => {
        entry.timer = null;
        void this.flush(material.id);
      }, this.debounceMs);
      return true;
    }

    async flush(materialId) {
      const entry = this.entries.get(String(materialId));
      if (!entry || entry.blocked) return false;
      if (entry.timer !== null) {
        clearTimeout(entry.timer);
        entry.timer = null;
      }
      if (entry.inFlight) return entry.inFlight;
      if (!entry.pending) return false;

      entry.pending = false;
      const snapshot = clone(entry.material);
      const snapshotGeneration = entry.generation;
      const expectedRevision = Number.isInteger(snapshot.revision) && snapshot.revision >= 0 ? snapshot.revision : 0;
      const body = JSON.stringify({ expected_revision: expectedRevision, document: snapshot });
      const keepalive = utf8ByteLength(body) <= MAX_KEEPALIVE_BODY_BYTES;
      const request = this._enqueueRequest(async () => {
        try {
          const response = await this.fetch(`/api/material/documents/${encodeURIComponent(snapshot.id)}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body,
            keepalive,
          });
          const data = await response.json().catch(() => ({}));
          if (response.status === 409) {
            entry.blocked = true;
            entry.pending = false;
            this.onConflict(entry.material, data.detail || {});
            return false;
          }
          if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
          const saved = data.document;
          if (!saved || saved.id !== snapshot.id || !Number.isInteger(saved.revision)) {
            throw new Error("Máy chủ trả về revision vật liệu không hợp lệ.");
          }
          entry.material.revision = saved.revision;
          entry.material.schema_version = saved.schema_version;
          this._clearDraft(snapshot.id, snapshotGeneration);
          if (entry.legacyDraft) {
            this._clearDraft(entry.legacyDraft.id, entry.legacyDraft.generation);
            entry.legacyDraft = null;
          }
          return true;
        } catch (error) {
          this.onError(entry.material, error);
          return false;
        }
      });
      entry.inFlight = request.finally(() => {
        entry.inFlight = null;
        if (entry.pending && !entry.blocked) void this.flush(snapshot.id);
      });
      return entry.inFlight;
    }

    async restorePendingDrafts(materials) {
      let restored = 0;
      let conflicts = 0;
      for (const material of materials || []) {
        if (!material || typeof material.id !== "string") continue;
        let draftId = material.id;
        let draft = this._readDraft(draftId);
        let isLegacyDraft = false;
        if (!draft && typeof material.source?.legacy_document_id === "string") {
          draftId = material.source.legacy_document_id;
          draft = this._readDraft(draftId);
          isLegacyDraft = Boolean(draft);
        }
        if (!draft) continue;
        const serverRevision = Number.isInteger(material.revision) && material.revision >= 0 ? material.revision : 0;
        if (isLegacyDraft) {
          const legacyRevision = material.source.legacy_revision;
          if (!Number.isInteger(legacyRevision) || draft.document.revision !== legacyRevision) {
            conflicts += 1;
            this.onConflict(material, {
              current_revision: legacyRevision,
              draft_revision: draft.document.revision,
              local_draft: true,
              migrated_identity: true,
            });
            continue;
          }
          const currentIdentity = {
            id: material.id,
            source: clone(material.source),
            display_code: material.display_code,
            schema_version: material.schema_version,
            revision: serverRevision,
            selected: material.selected,
          };
          Object.assign(material, clone(draft.document), currentIdentity);
          this.schedule(material);
          const entry = this.entries.get(material.id);
          if (entry) entry.legacyDraft = { id: draftId, generation: draft.generation };
          restored += 1;
          continue;
        }
        if (draft.document.revision !== serverRevision) {
          if (draft.document.revision < serverRevision) {
            const draftContent = clone(draft.document);
            const serverContent = clone(material);
            delete draftContent.revision;
            delete draftContent.selected;
            delete serverContent.revision;
            delete serverContent.selected;
            if (stableStringify(draftContent) === stableStringify(serverContent)) {
              this._clearDraft(material.id, draft.generation);
              continue;
            }
          }
          conflicts += 1;
          this.onConflict(material, {
            current_revision: serverRevision,
            draft_revision: draft.document.revision,
            local_draft: true,
          });
          continue;
        }
        const selected = material.selected;
        Object.assign(material, clone(draft.document));
        if (selected !== undefined) material.selected = selected;
        this.schedule(material);
        restored += 1;
      }
      return { restored, conflicts };
    }

    async flushAll() {
      const ids = Array.from(this.entries.keys());
      await Promise.all(ids.map(async (id) => {
        const entry = this.entries.get(id);
        while (entry && !entry.blocked) {
          if (entry.timer !== null) {
            clearTimeout(entry.timer);
            entry.timer = null;
          }
          if (entry.inFlight) {
            await entry.inFlight;
          } else if (entry.pending) {
            await this.flush(id);
          } else {
            break;
          }
        }
      }));
      return true;
    }

    async rebaseFromServer(materials) {
      for (const material of materials || []) {
        if (!material || typeof material.id !== "string") continue;
        const entry = this.entries.get(material.id);
        if (!entry) continue;
        if (entry.timer !== null) {
          clearTimeout(entry.timer);
          entry.timer = null;
        }
        entry.pending = false;
        if (entry.inFlight) await entry.inFlight;
        if (entry.timer !== null) {
          clearTimeout(entry.timer);
          entry.timer = null;
        }
        entry.pending = false;
        entry.material = material;
        entry.blocked = false;
      }
      return true;
    }
  }

  return { MaterialDocumentPersistence, mergeScannedMaterials };
});
