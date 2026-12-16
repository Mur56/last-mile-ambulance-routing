# Licence and artifact policy

## Scope

`LICENSE` applies to repository-authored source and documentation whose contributors have authority
to license it. It does not relicense dependencies, container images, model weights, datasets, OSM
data, map styles, fonts, icons, noise/audio, or external services. Each retains its upstream terms.

“Open source and free” is permitted only for a fully inventoried local path where every exact
artifact has a reviewed licence allowing the intended academic use/distribution. It means no
software licence fee; it does not mean free hardware, electricity, storage, bandwidth, or labour.
Optional OpenAI is proprietary and metered and is excluded from open-source/offline/zero-cost claims.

## Admission workflow

Before adding or freezing any runtime, development dependency, image, binary, model, dataset, font,
icon, noise, map style, or media asset, record:

1. canonical source URL and supplier;
2. exact version/tag and immutable digest/hash;
3. SPDX expression and original licence/NOTICE text hash;
4. copyright/attribution and source-offer/share-alike/redistribution obligations;
5. intended use, modification, bundling, publication, and model/data interaction;
6. whether redistribution is allowed, restricted, or replaced by a checksum-verified fetch script;
7. reviewer, review date, and decision; and
8. SBOM/provenance linkage and vulnerability/EOL status.

Unknown, custom, non-commercial, research-only, field-of-use, source-available, or copyleft licences
require named review. Automated scanners assist but do not replace reading the applicable terms.

## Release gates

A release/academic bundle is blocked if it contains an unpinned image/model/binary, missing required
notice/attribution/source offer, unknown or incompatible licence without approval, prohibited
redistribution, an EOL base, unreviewed generated artifact, or OSM-derived data without ODbL
provenance/visible attribution. Generate SPDX or CycloneDX SBOMs for source dependencies and each
container image and compare them with the reviewed inventory.

Map data and software are separate: OpenStreetMap/Geofabrik-derived data remains ODbL and requires
attribution/provenance; it is not relicensed under Apache-2.0. Map styles, glyphs, sprites, and fonts
each require their own review.

Model runtime and weights are also separate: Ollama runtime licensing does not determine a model's
licence. Record exact blob/digest, quantization, upstream terms, and redistribution decision. The
named local model is a candidate until this review is complete.

## Current maturity

[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) is a preliminary component inventory based on
declared code/Compose dependencies. It is not a generated complete transitive inventory and does not
satisfy the release gate by itself. Mutable container tags in the development scaffold and missing
model/map artifacts must be resolved before any reproducibility freeze.

## Contributions

Contributors must not paste code, data, audio, images, prompts, documentation, or generated output
whose origin/licence they cannot document. A contribution is made under Apache-2.0 unless it clearly
identifies a separately licensed vendored file. Preserve upstream notices and mark modified files as
required. Suspected licence problems are handled as release blockers, not removed from history
without review.
