# Material conversion coverage

The material document remains the source of truth. Export packages keep the source maps, generate a per-material report, and state whether each property is directly assigned, approximated, baked, or unsupported. `generated` means the script or manifest was produced and covered by local tests; it does not mean the target host imported or rendered it.

| Parameter | Corona Physical | Corona Legacy | V-Ray 3ds Max | SketchUp fallback / V-Ray for SketchUp | D5 PBR |
|---|---|---|---|---|---|
| Base Color | Direct bitmap | Direct bitmap | Direct diffuse bitmap | Direct SketchUp texture fallback; no unverified `.vrmat` is emitted | Preserved, then Level baked in linear color |
| Level | Direct `baseLevel` | Direct `levelDiffuse` | Approximate diffuse-color multiplier | Unsupported | Baked into Base Color; manifest scalar reset to 1 |
| Roughness | Direct `baseRoughness` | Approximate `1 - roughness` into glossiness | Direct scalar as inverse `reflect_glossiness`; Noise map route is approximate because map/scalar combination needs host validation | Unsupported | Roughness map baked from scalar and Noise where selected |
| Height bump / normal | Height/normal map plus separate strength and `CoronaNormal` graph | Height/normal map plus separate strength and `CoronaNormal` graph | Approximate bump amount; `VRayNormalMap` is generated but needs host check | Unsupported in the SketchUp fallback | Source maps preserved separately; strength and combination need manual assignment |
| IOR | Direct base IOR | Direct Fresnel IOR | Fresnel IOR property probe; generated but host-unverified | Unsupported; no V-Ray `.vrmat` without verified schema | Unsupported by the PBR importer |
| Texture scale | Relative UV repeat `1 / scale` | Relative UV repeat `1 / scale` | Relative UV repeat `1 / scale` | Assumes a 1200×2400 mm base size unless source scale is known | Manifest carries reciprocal UV stretch; importer does not apply it automatically |
| Metalness | Direct | Unsupported | Direct property probe | Unsupported | Written to the PBR manifest for manual entry |
| Thin shell, anisotropy, translucency, caustics, dispersion, clearcoat | Direct Physical fields generated | Unsupported | Unsupported until a versioned adapter is verified | Unsupported | Unsupported by the PBR importer |
| Refraction amount | Direct | Direct | Approximate refraction color | Unsupported | Unsupported |
| Opacity | Direct | Direct | Approximate opacity color; map can be routed | Unsupported | Scalar × Noise is baked to an opacity map when selected |
| Noise → refraction / roughness / IOR / opacity / displacement / none | Physical wires to selected property; displacement map generated | Refraction/roughness/IOR/opacity supported by generated wires; displacement modifier is unsupported | Refraction, glossiness, Fresnel IOR, opacity map routes generated; roughness scalar/map combination is approximate; displacement unsupported | Unsupported | Roughness/opacity are baked; height is preserved; IOR/refraction and unused routes are reported unresolved |

Normal maps are copied without channel flipping. D5 documents DirectX normal convention, but the source convention is unknown, so users should inspect the normal map before import. D5's one-click PBR importer uses recognized filename suffixes; generated Base Color, roughness, opacity, and height maps use those suffixes. [D5 map naming](https://docs.d5render.com/user-guide/material/what-is-the-correct-naming-convention-when-importing-pbr-maps-with-one-click), [D5 material UV and normal controls](https://docs.d5render.com/user-guide/material).

V-Ray's material reference uses `reflect_glossiness`, `fresnel_ior`, `bump_amount`, and `metalness` in its feature mapping. Roughness and glossiness are inverse controls, and Chaos notes the roughness option is unavailable on V-Ray GPU. The exporter now probes the version-dependent MAXScript property aliases and prints a warning for any missing assignment; the package report remains `generated` until a target version imports and renders it. [V-Ray material reference](https://docs.chaos.com/pages/viewpage.action?pageId=60102788), [V-Ray feature/property mapping](https://docs.chaos.com/display/ARENA/V-Ray%2Bfor%2B3ds%2BMax%2BFeatures).

Corona Physical Level multiplies both the constant color and texmap. Legacy is kept as a separate workflow, with roughness converted to inverse glossiness. [Corona Physical Material reference](https://docs.chaos.com/display/CRMAX/Corona%2BPhysical%2BMaterial).

## Validation status

- Python tests cover every listed parameter result, Noise route reporting, roughness/glossiness inversion, sRGB Level baking, scalar map baking, and preservation of original files.
- The bundled RTX 3050 render check verifies the scene and Cycles/OIDN output, not V-Ray/Corona/SketchUp/D5 host behavior.
- `tools/host_validation/material_roundtrip.ms` loads generated 3ds Max material libraries and records available parameter values and the running host version. It is a local manual harness; it does not certify a renderer without a render fixture comparison.
- `tools/host_validation/sketchup_import_check.rb` records SketchUp's imported texture paths and scale after the Ruby fallback runs.
- No native `.d5mat` is generated. The D5 package is a PBR texture set plus a report/manifest.
- No V-Ray for SketchUp `.vrmat` is emitted until its official schema or a valid host-generated reference is available; the current Ruby script only creates a basic SketchUp material.
