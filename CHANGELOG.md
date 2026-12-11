# AMVFX Changelog

Every version from the original release to the latest. The app shows the newest entry under Updates > Latest Update and the full archive under Updates > Archive.

## v0.114.0 — 2026-12-11

- AMV Looks Pack moths (WIP): looks gain a spatial moths field — pale night moths fluttering through the frame, each a seeded pair of cream wing ellipses angled like a shallow V around a dark body, wings semi-translucent so the scene shows through, strength scaling count and opacity, the seed re-fluttering them per frame in sequences (same seed, same moths) — with a new Mothlight built-in (72 built-ins now), a moths slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Magic Bullet Film joins detection — it unlocks a Film stock grade preset (a film-stock emulation pass for the finished composite, finished with a Deep Glow pass when installed); locked, it names Magic Bullet Film as the plugin needed
- bug fix (changelog headings): a build-metadata heading ("## v0.114.0+build5 — 2026-12-11", "## v0.114.0-rc.1+exp.2 — 2026-12-11") polluted the date, so Updates > Latest Update and Archive showed "+build5 — 2026-12-11" as the date and dropped the metadata from the version; the metadata now stays on the version and the real date is kept

## v0.113.0 — 2026-12-11

- AMV Looks Pack cobwebs (WIP): looks gain a spatial cobwebs field — dusty webs strung in the frame corners, seeded radial strands fanning from each corner plus sagging concentric arcs between them, drawn as soft pale-grey threads fading with distance from the corner, strength scaling reach and opacity, the seed re-stringing the webs per frame in sequences (same seed, same cobwebs) — with a new Cobweb Corner built-in (71 built-ins now), a cobwebs slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Magic Bullet Renoiser joins detection — it unlocks a Renoiser clean plate preset (a denoise pass for the finished composite that keeps grain character while cleaning noise, finished with a Deep Glow pass when installed); locked, it names Magic Bullet Renoiser as the plugin needed
- bug fix (changelog headings): a prerelease-suffix heading ("## v0.113.0-beta — 2026-12-11", "## v0.113.0-rc.1 — 2026-12-11") was read as the date separator, so Updates > Latest Update and Archive showed "beta — 2026-12-11" as the date and dropped the suffix from the version; the suffix now stays on the version and the real date is kept

## v0.112.0 — 2026-12-11

- AMV Looks Pack dew (WIP): looks gain a spatial dew field — morning dewdrops scattered across the frame, each a seeded pale blue-green lens with a bright upper-left highlight and a darker lower rim so they read as water beads, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same dew) — with a new Dewdrop Dawn built-in (70 built-ins now), a dew slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Magic Bullet Mojo joins detection — it unlocks a Mojo blockbuster grade preset (a teal-and-orange blockbuster grade for the finished composite, finished with a Deep Glow pass when installed); locked, it names Magic Bullet Mojo as the plugin needed
- bug fix (changelog headings): a semicolon, middle-dot, bullet, slash or tilde separator heading ("## v0.112.0; 2026-12-11", "## v0.112.0 · 2026-12-11", "## v0.112.0 • 2026-12-11", "## v0.112.0 / 2026-12-11", "## v0.112.0 ~ 2026-12-11") polluted the date with the separator, so Updates > Latest Update and Archive showed a broken date; those separators are now accepted like a dash

## v0.111.0 — 2026-12-11

- AMV Looks Pack frost (WIP): looks gain a spatial frost field — crystalline frost creeping in from the frame edges, a seeded noise field thresholded by distance to the nearest edge so feathery pale-blue crystals reach furthest at the corners and thin toward the centre, strength scaling reach and opacity, the seed re-growing the pattern per frame in sequences (same seed, same frost) — with a new Frostbite Frame built-in (69 built-ins now), a frost slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Magic Bullet Cosmo joins detection — it unlocks a Cosmo skin finish preset (a Cosmo skin-smoothing pass for character close-ups, finished with a Deep Glow pass when installed); locked, it names Magic Bullet Cosmo as the plugin needed
- bug fix (changelog headings): a colon, comma or pipe separator heading ("## v0.111.0: 2026-12-11", "## v0.111.0, 2026-12-11", "## v0.111.0 | 2026-12-11") failed the heading match entirely or polluted the date with the pipe, so that release vanished from Updates > Latest Update and Archive or showed a broken date; those separators are now accepted like a dash

## v0.110.0 — 2026-12-11

- AMV Looks Pack icicles (WIP): looks gain a spatial icicles field — tapered ice spikes hanging from the top edge, each a seeded-length cone narrowing to a bright tip with a pale centre ridge and icy blue body, scattered along the top by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same icicles) — with a new Icicle Cathedral built-in (68 built-ins now), an icicles slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): The Foundry Keylight joins detection — it unlocks a Keylight finish preset (a Keylight key with screen-colour cleanup for green/blue-screen character plates, finished with a Deep Glow pass when installed); locked, it names Keylight as the plugin needed
- bug fix (changelog headings): a spelled-out prefix heading ("## Version 0.110.0 — 2026-12-11" or "## Release v0.110.0 — 2026-12-11") failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; the prefix word is now skipped before the version

## v0.109.0 — 2026-12-11

- AMV Looks Pack snowflakes (WIP): looks gain a spatial snowflakes field — six-armed crystalline flakes drifting across the frame, each a bright icy core with six radiating arms and chevron branches, rotated on a seeded heading, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-rotating them per frame in sequences (same seed, same snowflakes) — with a new Snowflake Waltz built-in (67 built-ins now), a snowflakes slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Boris FX Particle Illusion joins detection — it unlocks a Particle Illusion burst preset (an emitter burst anchored to the alpha-isolated character for impact and transformation beats, with a Deep Glow finish when installed); locked, it names Boris FX Particle Illusion as the plugin needed
- bug fix (changelog headings): a Keep-a-Changelog style heading with a bracketed version ("## [v0.109.0] - 2026-12-11") failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; the brackets are now stripped and a bracketed date is unwrapped likewise

## v0.108.0 — 2026-12-11

- AMV Looks Pack seashells (WIP): looks gain a spatial seashells field — fan shells scattered along the lower frame, each a ribbed fan wedge in cream and blush pink with radiating darker ribs and a pale hinge, tilted on a seeded heading, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-tilting them per frame in sequences (same seed, same seashells) — with a new Seashell Shore built-in (66 built-ins now), a seashells slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Boris FX Silhouette joins detection — it unlocks a Silhouette roto finish preset (a hand-finished roto matte tightening the AMVFX alpha edge for the relight composite, with a Deep Glow finish when installed); locked, it names Boris FX Silhouette as the plugin needed
- bug fix (changelog headings): a release heading with a parenthesised date ("## v0.108.0 (2026-12-11)") failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; the parentheses are now stripped and the date inside is kept

## v0.107.0 — 2026-12-11

- AMV Looks Pack pinecones (WIP): looks gain a spatial pinecones field — brown cones tumbling through the frame, each a tapered oval body banded with darker scale arcs and a pale tip, tilted on a seeded heading, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-tilting them per frame in sequences (same seed, same pinecones) — with a new Pinecone Hollow built-in (65 built-ins now), a pinecones slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Knoll Light Factory (Maxon / Red Giant) joins detection — it unlocks a Knoll flare finish preset (a cinematic lens flare riding the relight's brightest highlight, with a Deep Glow finish when installed); locked, it names Knoll Light Factory as the plugin needed
- bug fix (changelog headings): a release heading left as "## v0.107.0 —" with the dash typed but the date never filled in failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; a trailing dash with no date now parses with an empty date

## v0.106.0 — 2026-12-11

- AMV Looks Pack mushrooms (WIP): looks gain a spatial mushrooms field — toadstools sprouting along the lower frame, each a cream stem under a red domed cap dotted with pale spots and a slight seeded lean, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-leaning them per frame in sequences (same seed, same mushrooms) — with a new Toadstool Grove built-in (64 built-ins now), a mushrooms slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Goodbye Greenscreen (Plugin Everything) joins detection — it unlocks a Clean key composite preset (a clean green-screen key so the relit character drops onto the stage plate without spill or chatter, with a Deep Glow finish when installed); locked, it names Goodbye Greenscreen as the plugin needed
- bug fix (changelog headings): a release heading typed as "##v0.106.0" with no space after the hashes, or "## 0.106.0" with no v — both common hand-typed forms — failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; both forms now parse, with the version normalised to carry its v

## v0.105.0 — 2026-12-11

- AMV Looks Pack acorns (WIP): looks gain a spatial acorns field — autumn acorns tumbling through the frame, each a tan teardrop nut with a pointed tip under a darker cap and short stem, tilted on a seeded heading, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-tilting them per frame in sequences (same seed, same acorns) — with a new Acorn Drop built-in (63 built-ins now), an acorns slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): VC Reflect (Video Copilot) joins detection — it unlocks a Floor reflection preset (a glossy floor reflection under the relit character so the stage plate reads as a polished surface, with a Shadow Studio contact shadow when installed); locked, it names VC Reflect as the plugin needed
- bug fix (changelog wrap): a changelog item hard-wrapped by an editor at a column, with the continuation line flush-left and unindented, silently lost its continuation in Updates > Latest Update and Archive because only indented lines counted as wrapped; a flush-left line directly after an item now joins it, while a blank line still breaks the wrap so a following paragraph is never glued on

## v0.104.0 — 2026-12-11

- AMV Looks Pack ladybugs (WIP): looks gain a spatial ladybugs field — round red shell domes crawling through the lower frame, each with a seeded heading, black spots scattered on the shell, a dark centre seam and head, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-heading them per frame in sequences (same seed, same ladybugs) — with a new Ladybug Meadow built-in (62 built-ins now), a ladybugs slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Quick Chromatic Aberration (Plugin Everything) joins detection — it unlocks a Chromatic fringe preset (lens-style colour fringing on the relit character so highlights split at the frame edges, with a Deep Glow finish when installed); locked, it names Quick Chromatic Aberration as the plugin needed, and the CEP panel lists it
- bug fix (changelog bullets): a changelog item written as a "+ item" plus bullet or indented "  - item" — both common editor autoformats — was silently dropped from, or glued onto the previous item in, Updates > Latest Update and Archive because the parser required a flush-left dash/star; plus and indented bullets now parse as their own items

## v0.103.0 — 2026-12-11

- AMV Looks Pack bees (WIP): looks gain a spatial bees field — plump honeybees drifting through the upper frame, each a golden oval abdomen banded with dark stripes along a seeded heading, a dark head and two translucent wings swept up either side, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-heading them per frame in sequences (same seed, same bees) — with a new Honeybee Drift built-in (61 built-ins now), a bees slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Real Glow (Plugin Everything) joins detection — it unlocks a Real glow finish preset (physically-shaped glow falloff on the relit character so rim lights and highlights bloom like a lens, with a Deep Glow finish when installed); locked, it names Real Glow as the plugin needed, and the CEP panel lists it
- bug fix (changelog bullets): a changelog item written with a tab after the dash or a star bullet — both common editor autoformats — was silently dropped from Updates > Latest Update and Archive because the parser required exactly "- "; tab and star bullets now parse like plain ones

## v0.102.0 — 2026-12-11

- AMV Looks Pack dragonflies (WIP): looks gain a spatial dragonflies field — slender jewel-toned dragonflies hovering in the upper frame, each a tapered abdomen along a seeded heading with two pairs of translucent swept-back wings and a bright head, tinted from a meadow palette and scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-heading them per frame in sequences (same seed, same dragonflies) — with a new Dragonfly Meadow built-in (60 built-ins now), a dragonflies slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Color Vibrance (Video Copilot) joins detection — it unlocks a Vibrance grade preset (push muted colours on the relit character while skin and saturated costume tones stay protected, with a Deep Glow finish when installed); locked, it names Color Vibrance as the plugin needed, and the CEP panel lists it
- bug fix (changelog BOM): a UTF-8 byte-order mark at the start of CHANGELOG.md — Windows Notepad's default save — glued itself to the first heading, so the newest release vanished from Updates > Latest Update while older entries still parsed; the BOM is now stripped before parsing

## v0.101.0 — 2026-12-11

- AMV Looks Pack paper planes (WIP): looks gain a spatial paperplanes field — folded paper darts gliding across the upper frame, two shaded wings either side of a darker centre keel, nose along a seeded heading with a dashed wavy flight trail behind each tail, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-heading them per frame in sequences (same seed, same planes) — with a new Paper Plane Flight built-in (59 built-ins now), a paperplanes slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Beauty Box (Digital Anarchy) joins detection — it unlocks a Beauty pass preset (skin smoothed on the relit character while eyes, hair and line art stay crisp, with a Deep Glow finish when installed); locked, it names Beauty Box as the plugin needed, and the CEP panel lists it
- bug fix (changelog dates): a release heading dated with spaces — "## v0.101.0 — Dec 11, 2026" — failed the heading match entirely, so that release and its items vanished from Updates > Latest Update and Archive; the date is now read as the rest of the heading line

## v0.100.0 — 2026-12-11

- AMV Looks Pack pinwheels (WIP): looks gain a spatial pinwheels field — garden pinwheels in the upper frame, each six folded triangular blades alternating two festival tints around a bright hub on a thin stick, turned to a seeded angle and scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering and re-turning them per frame in sequences (same seed, same pinwheels) — with a new Pinwheel Garden built-in (58 built-ins now), a pinwheels slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Text Anarchy (Digital Anarchy) joins detection — it unlocks an Animated title preset (letters assemble, scatter and settle over the relit character on the beat, with a Deep Glow finish when installed); locked, it names Text Anarchy as the plugin needed, and the CEP panel lists it
- bug fix (updater local version): a corrupt or unreadable VERSION file — binary bytes from a bad unzip, a locked file — raised UnicodeDecodeError/OSError and killed the whole update check before it started; it now falls back to the packaged version, and replacement-character garbage is never reported as a version

## v0.99.0 — 2026-12-11

- AMV Looks Pack kites (WIP): looks gain a spatial kites field — diamond festival kites in the upper frame, each a two-tone sail with cross spars and a wavy tail strung with little bows, tinted from a festival palette and scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same kites) — with a new Kite Festival built-in (57 built-ins now), a kites slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Ray Dynamic Color joins detection — it unlocks a Palette grade preset (grade the relit character from a saved palette so light gels, look tint and title colours pull from one palette, with a Deep Glow finish when installed); locked, it names Ray Dynamic Color as the plugin needed, and the CEP panel lists it
- bug fix (updater model changes): the v0.98.0 malformed-manifest fix missed the removed-model branch — a removed model whose old entry was a string or list still crashed the model-change diff with a raw AttributeError; removed entries now go through the same guard and still produce their notice

## v0.98.0 — 2026-12-11

- AMV Looks Pack balloons (WIP): looks gain a spatial balloons field — glossy party balloons drifting in the upper frame, each an ellipse body with a soft edge, specular highlight, knot and thin wavy string, tinted from a party palette and scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same balloons) — with a new Balloon Party built-in (56 built-ins now), a balloons slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Flow joins detection — it unlocks an Ease-curve keyframes preset (apply saved Flow ease curves to the relight and camera keyframes so light moves and pushes ease like hand-tuned graph-editor curves, with an Animation Composer transition finish when installed); locked, it names Flow as the plugin needed, and the CEP panel lists it
- bug fix (updater model changes): a hand-edited or corrupt models.json — local or remote — whose "models" or a model entry was a string or list crashed the model-change diff with a raw AttributeError; malformed shapes now read as empty and well-formed entries still produce their added/replaced/removed notices

## v0.97.0 — 2026-12-11

- AMV Looks Pack fireworks (WIP): looks gain a spatial fireworks field — radial spark bursts in the upper frame, each a bright core with sharp spokes fading outward, a shell ring and a soft halo, tinted from a small palette and scattered by a seeded RNG, strength scaling burst count and opacity, the seed re-scattering them per frame in sequences (same seed, same fireworks) — with a new Fireworks Night built-in (55 built-ins now), a fireworks slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Unmult joins detection — it unlocks a Black-background composite preset (drop the black background out of a glow, fire or light overlay so it composites cleanly over the relit character, with a Deep Glow finish when installed); locked, it names Unmult as the plugin needed, and the CEP panel lists it
- bug fix (updater recent commits): a commits payload with wrong field types — a non-string sha, message or date, or a non-dict commit/committer from a proxy, mock or changed API — crashed the update check's changelog fetch with a raw AttributeError/TypeError, breaking its never-raises promise; fields are now coerced defensively and good entries still parse

## v0.96.0 — 2026-12-11

- AMV Looks Pack comet shower (WIP): looks gain a spatial comets field — shooting stars streaking down-right across the upper frame, each a bright cool white-blue head with a long fading tail behind it, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same comets) — with a new Comet Shower built-in (54 built-ins now), a comets slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): BeatEdit joins detection — it unlocks a Beat-sync markers preset (detect the song's beats and drop markers on them so relight pulses, look changes and cuts land on the beat, with a Trapcode Sound Keys audio-reactive finish when installed); locked, it names BeatEdit as the plugin needed, and the CEP panel lists it
- bug fix (updater version parsing): a version chunk with more than Python's 4300-digit integer limit (a corrupt or hostile VERSION file) crashed the update check with a raw ValueError; digit runs are now capped before parsing, keeping their leading digits so ordering still reads correctly

## v0.95.0 — 2026-12-11

- AMV Looks Pack sky lanterns (WIP): looks gain a spatial lanterns field — warm paper lanterns with a bright flame core and soft halo drifting up into a night sky, nearer (lower) lanterns larger and brighter, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same lanterns) — with a new Sky Lanterns built-in (53 built-ins now), a lanterns slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Dehancer joins detection — it unlocks a Dehancer film grade preset (photochemical film emulation over the relit character — halation, bloom, grain and print colour in one pass, with a Deep Glow finish when installed); locked, it names Dehancer as the plugin needed, and the CEP panel lists it
- bug fix (updater version parsing): a prerelease/build suffix merged into the patch number — "0.94.0-rc1" parsed as 0.94.1, newer than the 0.94.0 release, so the updater would offer that phantom update forever (same for "+build5"); suffixes are now cut before parsing, and superscript digits (which pass isdigit() but crash int()) no longer kill the update check

## v0.94.0 — 2026-12-11

- AMV Looks Pack northern lights (WIP): looks gain a spatial aurora field — wavy green-to-violet curtains across the upper frame with fine ray striations, brightness falling off below the seeded curtain edge so the character stays clear, strength scaling opacity, the seed shifting the curtain per frame in sequences (same seed, same aurora) — with a new Northern Lights built-in (52 built-ins now), an aurora slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): FilmConvert joins detection — it unlocks a film-stock grade preset (film-stock emulation over the relit character, with a Deep Glow finish when installed); locked, it names FilmConvert as the plugin needed, and the CEP panel lists it
- bug fix (plugin detection): an effect name carrying control characters or lone surrogates internally (e.g. "Deep\nGlow" in hand-edited panel JSON) normalised to a match and reached the CEP host as that literal matchName — a dead Apply, and a surrogate crashes UTF-8 writes; such a field now reads as absent instead of being rewritten into a fabricated name

## v0.93.0 — 2026-12-11

- AMV Looks Pack morning mist (WIP): looks gain a spatial mist field — soft pale fog bands pooling low in frame so the character's feet sink into mist while the face stays clear, density undulating in seeded horizontal bands, strength scaling opacity, the seed shifting the bands per frame in sequences (same seed, same mist) — with a new Morning Mist built-in (51 built-ins now), a mist slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Data Glitch (Rowbyte) joins detection — it unlocks a data-glitch cut preset (datamosh-style glitch burst smearing the relit character into the next shot on the beat, with a Deep Glow finish when installed); locked, it names Data Glitch as the plugin needed, and the CEP panel lists it
- bug fix (accent colour): an accent value with a trailing newline ("#aabbcc" plus newline, e.g. pasted or hand-edited) passed validation — the regex end-anchor also matches before a final newline — and the newline was stored into the setting; accent colours now must match exactly, anything else falls back to the default

## v0.92.0 — 2026-12-11

- AMV Looks Pack spring pollen (WIP): looks gain a spatial pollen field — soft yellow-green specks drifting through sunlit air, slightly larger and more saturated than dust motes, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same pollen) — with a new Spring Pollen built-in (50 built-ins now), a pollen slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): GEOlayers (aescripts + aeplugins) joins detection — it unlocks an animated map backdrop preset (routes, pins and labels drawing on behind the relit character as the edit travels, with a Deep Glow finish when installed); locked, it names GEOlayers as the plugin needed, and the CEP panel lists it
- bug fix (deeply nested preset settings): preset settings nested thousands of levels deep (hand-edited or imported) crashed the save with a bare RecursionError instead of a plain refusal; settings deeper than 64 levels now refuse with a clear error and existing presets stay untouched

## v0.91.0 — 2026-12-11

- AMV Looks Pack dust motes (WIP): looks gain a spatial dust field — tiny soft warm-white specks drifting as if in a shaft of window light, sizes and brightness varied by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same motes) — with a new Dust Motes built-in (49 built-ins now), a dust slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Displacer Pro (Plugin Everything) joins detection — it unlocks a depth-displacement preset (warp the relit character / plate driven by the AMVFX depth pass, heat-haze / water / dream-warp distortion following scene depth, with a Deep Glow finish when installed); locked, it names Displacer Pro as the plugin needed, and the CEP panel lists it
- bug fix (look names): saving a custom look cleans its name ("My  Look" is stored as "My Look"), but find/export/delete and built-in lookup only stripped the ends — a pasted newline or double space silently missed the look it plainly named, and delete left it in place; lookups now clean names exactly like save does

## v0.90.0 — 2026-12-11

- AMV Looks Pack rising embers (WIP): looks gain a spatial embers field — warm sparks with a bright yellow-orange core and soft red halo, denser toward the bottom of frame as if rising from a fire below, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same embers) — with a new Rising Embers built-in (48 built-ins now), an embers slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Shadow Studio (Plugin Everything) joins detection — it unlocks a Shadow Studio ground-shadow preset (soft diffuse cast shadow from the character alpha grounding the relit character on the plate, falling away from the key light, with a Deep Glow finish when installed); locked, it names Shadow Studio as the plugin needed, and the CEP panel lists it
- bug fix (import user data): importing a full user-data backup wrote custom presets raw, bypassing every preset guard — a lone-surrogate name crashed the UTF-8 write, Infinity settings wrote invalid JSON, and case-duplicate names both landed so the reload silently dropped one; imported presets now go through the same save path as everywhere else, with corrupt entries dropped and good ones landing cleaned

## v0.89.0 — 2026-12-11

- AMV Looks Pack floating feathers (WIP): looks gain a spatial feathers field — tapered vanes either side of a pale central shaft, tilted as if drifting in white/pastel tones, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same feathers) — with a new Floating Feathers built-in (47 built-ins now), a feathers slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Animation Composer (Mister Horse) joins detection — it unlocks an Animation Composer transitions preset (preset transitions and text animations cut the relit character in and out on the beat, with a Deep Glow finish when installed); locked, it names Animation Composer as the plugin needed, and the CEP panel lists it
- bug fix (custom preset settings): preset settings were written to custom_presets.json unchecked — a set, bytes or a numpy scalar from the relight code crashed the save with a bare TypeError, Infinity/NaN wrote invalid JSON other parsers reject, int keys silently changed type on reload, and a circular reference blew up mid-write; settings are now made JSON-safe before anything is written (tuples, numpy scalars and int keys convert losslessly, the rest refuse with a clear error and existing presets stay untouched)

## v0.88.0 — 2026-12-11

- AMV Looks Pack butterflies (WIP): looks gain a spatial butterflies field — paired ellipse wings in a blue/violet/pink/orange palette either side of a dark body, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same butterflies) — with a new Butterfly Garden built-in (46 built-ins now), a butterflies slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Joysticks 'n Sliders (aescripts + aeplugins) joins detection — it unlocks a Joysticks face-rig preset (joystick and slider controllers drive the relit character's expressions from a few controls, with a Deep Glow finish when installed); locked, it names Joysticks 'n Sliders as the plugin needed, and the CEP panel lists it
- bug fix (custom preset names): relight preset names never got the cleaning look names did — a "\ud800" escape in an imported preset's name crashed the UTF-8 write of custom_presets.json with UnicodeEncodeError and control characters broke one-line preset lists; names now collapse surrogates/control characters to spaces on save, import and load, and save/delete/export match case-insensitively like custom looks (re-saving "Mine" as "MINE" no longer keeps both)

## v0.87.0 — 2026-12-11

- AMV Looks Pack golden stars (WIP): looks gain a spatial stars field — five-point gold star polygons scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same stars) — with a new Golden Stars built-in (45 built-ins now), a stars slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Limber (BattleAxe) joins detection — it unlocks a Limber limbs preset (IK arms and legs that bend at real joints over the relit character, with a Deep Glow finish when installed); locked, it names Limber as the plugin needed, and the CEP panel lists it
- bug fix (lone surrogates in .cube titles): a "\ud800" escape handed to write_cube as the title passed the control-character strip and crashed the UTF-8 write with UnicodeEncodeError (DEL passed too); titles now collapse lone surrogates and DEL to spaces, and 120-char truncation no longer leaves a trailing space

## v0.86.0 — 2026-12-11

- AMV Looks Pack floating hearts (WIP): looks gain a spatial hearts field — soft pink/red heart shapes scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same hearts) — with a new Sweet Hearts built-in (44 built-ins now), a hearts slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Overlord (BattleAxe) joins detection — it unlocks an Overlord vector shapes preset (Illustrator vector art brought into AE as native editable shape layers over the relit character, with a Deep Glow finish when installed); locked, it names Overlord as the plugin needed, and the CEP panel lists it
- bug fix (lone surrogates in look names): a "\ud800" escape in an imported preset's JSON survived name validation and crashed every UTF-8 write the name lands in — .cube TITLE, preset save — with UnicodeEncodeError; names now collapse lone surrogates to spaces like control characters, and 80-char truncation no longer leaves a trailing space

## v0.85.0 — 2026-12-11

- AMV Looks Pack party confetti (WIP): looks gain a spatial confetti field — small rotated paper rectangles in a bright palette, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same confetti) — with a new Party Confetti built-in (43 built-ins now), a confetti slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): RubberHose (BattleAxe) joins detection — it unlocks a RubberHose limbs preset (bendy arms and legs that stretch, swing and pose in AE without a full bone rig, with a Deep Glow finish when installed); locked, it names RubberHose as the plugin needed, and the CEP panel lists it
- bug fix (control characters in look names): a newline or other control character inside an imported preset's name survived validation and broke every one-line surface the name lands on — preset lists, the .cube TITLE, log lines; names now collapse control characters and runs of whitespace to single spaces

## v0.84.0 — 2026-12-11

- AMV Looks Pack soap bubbles (WIP): looks gain a spatial bubbles field — bright thin rims, faint cyan interiors and upper-left specular highlights, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering them per frame in sequences (same seed, same bubbles) — with a new Dream Bubbles built-in (42 built-ins now), a bubbles slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Duik (RxLab / Duduf) joins detection — it unlocks a Duik character-rig preset (rig the relit character's separated parts with bones, IK and controllers so hair, arms and props can be posed in AE, with a Deep Glow finish when installed); locked, it names Duik as the plugin needed, and the CEP panel lists it
- bug fix (array/memoryview look fields): a look field carrying a 1-element array only converted via NumPy's deprecated ndim>0-to-scalar path (a future NumPy errors, warnings-as-errors already did), and memoryview/bytearray values silently coerced like bytes; all are now refused plainly as non-numbers, while 0-d arrays and NumPy scalars stay valid

## v0.83.0 — 2026-12-11

- AMV Looks Pack glowing fireflies (WIP): looks gain a spatial fireflies field — warm yellow-green cores with a soft halo, each fly pulsing at its own phase, scattered by a seeded RNG, strength scaling count and opacity, the seed re-scattering the swarm per frame in sequences (same seed, same swarm) — with a new Firefly Night built-in (41 built-ins now), a fireflies slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Newton (Motion Boutique) joins detection — it unlocks a Newton physics-drop preset (drop relit props, letters or debris with real 2D physics so they land and settle on the ground plane, with a Deep Glow finish when installed); locked, it names Newton as the plugin needed, and the CEP panel lists it
- bug fix (huge-integer look crash): a look field carrying a huge integer (e.g. 10**400 from a hand-edited or imported preset) crashed validation with OverflowError from float(); it is finite and far out of range, so it now clamps by sign like any other out-of-range value

## v0.82.0 — 2026-12-11

- AMV Looks Pack falling autumn leaves (WIP): looks gain a spatial leaves field — warm gold-to-russet ellipses with a darker centre vein, scattered and rotated by a seeded RNG, strength scaling leaf count and opacity, the seed re-scattering them per frame in sequences (same seed, same fall) — with a new Autumn Leaves built-in (40 built-ins now), a leaves slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Lockdown (aescripts + aeplugins) joins detection — it unlocks a Lockdown surface-track preset (warp-track a sign, screen or wall in the plate so a relit element sticks through the camera move, with a Deep Glow finish when installed); locked, it names Lockdown as the plugin needed, and the CEP panel lists it
- bug fix (non-finite settings crash): a hand-edited settings.json carrying Infinity or 1e999 for an integer preference crashed update_settings with OverflowError (int(float("inf"))) and made load_settings silently drop every preference to defaults; non-finite values now fall back to that key's default like other bad values

## v0.81.0 — 2026-12-11

- AMV Looks Pack falling rain (WIP): looks gain a spatial rain field — thin pale-blue streaks slanted by a light wind, scattered by a seeded RNG, near drops longer and brighter and tails tapering, strength scaling streak count and opacity, the seed re-scattering them per frame in sequences (same seed, same fall) — with a new Rainy Day built-in (39 built-ins now), a rain slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Primatte Keyer (Maxon / Red Giant) joins detection — it unlocks a Primatte key preset (clean chroma key for the character plate before staging, spill suppression and edge refinement so hair keys without fringing, with a Deep Glow finish when installed); locked, it names Primatte Keyer as the plugin needed, and the CEP panel lists it
- bug fix (custom look name case): custom-look names are case-insensitive on find/load, but save/delete/export were not — re-saving "Mine" as "MINE" wrote both keys and the reload kept the first, so the new save silently vanished, deleting "mine" left "Mine" in place, and exporting "mine" refused a look find returned; all three now match case-insensitively (re-save replaces the case-variant)

## v0.80.0 — 2026-12-11

- AMV Looks Pack falling snow (WIP): looks gain a spatial snow field — soft white flakes scattered by a seeded RNG, near flakes bigger and brighter and far ones small, faint and a touch blue, strength scaling flake count and opacity, the seed re-scattering them per frame in sequences (same seed, same fall) — with a new Winter Snow built-in (38 built-ins now), a snow slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): VFX Supercomp (Maxon / Red Giant) joins detection — it unlocks a Supercomp finish preset (light wrap, edge blend and atmosphere so the staged character sits in the plate instead of on it, with a Deep Glow finish when installed); locked, it names VFX Supercomp as the plugin needed, and the CEP panel lists it
- bug fix (whitespace matchName applied): a whitespace-only matchName ("   ", hand-edited or partial panel JSON) passed the truthiness checks and reached the CEP host as a dead Apply, and a non-string matchName (123) was coerced into a matchName AE never reported; effect names are now kept only as real stripped strings, so such effects read locked with the detected-but-unfit message while a padded real name still applies, trimmed

## v0.79.0 — 2026-12-11

- AMV Looks Pack sakura petals (WIP): looks gain a spatial petals field — soft pink ellipses scattered by a seeded RNG, strength scaling petal count and opacity, the seed re-scattering them per frame in sequences (same seed, same fall), petal size scaling with the frame and colour varying from pale blush to deep pink — with a new Sakura Petals built-in (37 built-ins now), a petals slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Orb (Video Copilot) joins detection — it unlocks an Orb planet preset (a 3D sphere/planet behind the staged character, moon and planet-rise backdrops lit by the relight comp, with a Deep Glow finish when installed); detection keys on the VC matchName so AE's built-in Color Balance never false-positives, locked it names Orb as the plugin needed, and the CEP panel lists it
- bug fix (matchName-less effect applied): an effect with a display name but no matchName (hand-edited or partial panel JSON) could be picked as a preset's apply target, handing the CEP host an empty matchName and a dead Apply; such effects are now skipped when picking, so the preset reads locked with the detected-but-unfit message while a real effect beside it still applies

## v0.78.0 — 2026-12-11

- AMV Looks Pack shoujo sparkles (WIP): looks gain a spatial sparkle field — four-point star glints planted on the brightest highlight in each grid cell, arms fading with distance and diagonals shorter and dimmer, a highlight needing to clear an absolute floor and stand out from the frame mean so flat frames (even flat white) stay unchanged — with a new Shoujo Sparkle built-in (36 built-ins now), a sparkle slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Stardust (Superluminal) joins detection — it unlocks a Stardust particles preset (node-based 3D particles orbiting the staged character, sparkle fields and petal/ember drifts, with a Deep Glow finish when installed); locked, it names Stardust as the plugin needed, and the CEP panel lists it
- bug fix (stale detection flag): a hand-edited or stale detection mapping whose "detected" flag disagreed with its effects made the summary list a plugin missing while its presets were available (or claim a plugin nothing could apply), and nameless effects could be applied as an empty matchName; detected is now derived from the effects actually reported and nameless effects are dropped

## v0.77.0 — 2026-12-11

- AMV Looks Pack mirror floor (WIP): looks gain a spatial reflect field — the bottom band (up to ~28% of frame height) blends toward the frame flipped about the horizon row, strongest at the horizon and fading with depth like a glossy stage floor so the character stands on their own reflection, a flat frame staying unchanged — with a new Mirror Floor built-in (35 built-ins now), a reflect slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Heat Distortion (Video Copilot) joins detection — it unlocks a Heat shimmer preset (animated heat-haze distortion rising through the relit comp, the fire/explosion AMV accent, with a Deep Glow finish when installed); locked, it names Heat Distortion as the plugin needed, and the CEP panel lists it
- bug fix (partial plugin detection): a partial or hand-edited detection mapping (older panel JSON) crashed the plugin summary/availability with a raw AttributeError/KeyError, and an empty detection reported nothing missing at all; missing plugins now read as not detected, unknown ids from a newer registry are not reported, and junk shapes refuse plainly with ValueError

## v0.76.0 — 2026-12-11

- AMV Looks Pack cinema bars (WIP): looks gain a spatial letterbox field — pure-black cinematic bars top and bottom (up to ~14% of frame height each, the 2.39:1-in-16:9 crop), applied last so grain and glow never speckle the bars, with a one-row feathered edge and the centre of frame untouched — with a new Cinema Bars built-in (34 built-ins now), a letterbox slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Horizon joins detection — it unlocks a Horizon sky backdrop preset (a generated sky/environment behind the staged character so the relight has a world to sit in instead of a flat plate); locked, it names Trapcode Horizon as the plugin needed, and the CEP panel lists it
- bug fix (8/16-bit LUTs graded white): a uint8/uint16 LUT handed to apply_lut fell through to the float clip, so every entry above 1.0 applied as clipped white instead of its real value; uint8 now scales by 255 and uint16 by 65535 (mirroring image handling), and other integer dtypes (whose range is ambiguous) are refused plainly instead of clipping

## v0.75.0 — 2026-12-11

- AMV Looks Pack film light leak (WIP): looks gain a spatial lightleak field — a warm orange-red wash bleeding in from the top-right corner, screen-blended so it lifts shadows there and barely touches the opposite corner or bright highlights, holding still frame to frame — with a new Film Light Leak built-in (33 built-ins now), a lightleak slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Sound Keys joins detection — it unlocks a Sound Keys audio-reactive preset (audio keyframes from the track driving relight/look intensity so glow and rim pulse on the beat, with a Deep Glow finish when installed); locked, it names Trapcode Sound Keys as the plugin needed, and the CEP panel lists it
- bug fix (16-bit images graded white): a uint16 frame handed to a look or LUT fell through to the float clip, so every pixel above 1.0 — almost the whole frame — came out clipped white instead of its real mid-grey; uint16 now scales by 65535 like uint8 scales by 255, and other integer dtypes (whose range is ambiguous) are refused plainly instead of clipping

## v0.74.0 — 2026-12-11

- AMV Looks Pack ghost echo (WIP): looks gain a spatial echo field — fading copies of the frame shifted up-left, brightest-wins, so a bright character leaves distinct afterimages trailing behind the move instead of motion blur's smear, while a flat frame stays unchanged — with a new Ghost Echo built-in (32 built-ins now), an echo slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Lux joins detection — it unlocks a Lux point-light flare preset (lens flare generated from the AE 3D point lights in the relight comp, tracking the key light through the shot, with a Deep Glow finish when installed); locked, it names Trapcode Lux as the plugin needed, and the CEP panel lists it
- bug fix (non-numeric LUT): applying or writing a LUT silently coerced non-numeric arrays — a bool LUT became 0/1, a string LUT ("0.5") became numbers, datetimes became day counts — instead of refusing them like images already were; non-numeric LUT dtypes now raise a plain error in both apply_lut and write_cube while ordinary numeric LUTs still work

## v0.73.0 — 2026-12-11

- AMV Looks Pack motion blur (WIP): looks gain a spatial motionblur field — taps shifted along the horizontal average into a directional smear like a fast pan or a character dashing across frame, a flat frame staying unchanged — with a new Motion Rush built-in (31 built-ins now), a motionblur slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Tao joins detection — it unlocks a Tao ribbons preset (flowing 3D ribbons of light wrapping around the character, elegant energy trails for transformations and aura reveals, with a Deep Glow finish when installed); locked, it names Trapcode Tao as the plugin needed, and the CEP panel lists it
- bug fix (non-numeric image): grading an image silently coerced non-numeric arrays — a bool mask became 0/1 pixels, a string array ("0.5") became numbers, datetimes became day counts — instead of refusing them; non-numeric dtypes now raise a plain error while uint8/float/list images still grade fine

## v0.72.0 — 2026-12-11

- AMV Looks Pack spin blur (WIP): looks gain a spatial spinblur field — taps rotated around the centre average into arc-shaped smears like a camera whipping around the character, the centre staying sharp while a flat frame stays unchanged — with a new Spin Streak built-in (30 built-ins now), a spinblur slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Echospace joins detection — it unlocks an Echospace trails preset (echo clones of the character trailing behind the move, layered ghost copies fanning out on the beat, with a Deep Glow finish when installed); locked, it names Trapcode Echospace as the plugin needed, and the CEP panel lists it
- bug fix (custom look shadowing): saving a custom look refused a built-in name, but loading did not — a hand-edited or imported custom-looks file carrying e.g. "Zoom Rush" showed twice in the film-strip while apply-by-name always returned the built-in, leaving the custom look unreachable; case-duplicates ("Mine"/"MINE") were ambiguous the same way. Load now skips both, first name wins

## v0.71.0 — 2026-12-11

- AMV Looks Pack zoom blur (WIP): looks gain a spatial zoomblur field — taps sampled along the line toward the centre average into outward radial streaks like a fast punch-in, the centre staying sharp while a flat frame stays unchanged — with a new Zoom Rush built-in (29 built-ins now), a zoomblur slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Mir joins detection — it unlocks a Mir surface preset (animated 3D surface flowing behind the character, a rippling wireframe landscape for synthwave / digital-world scenes, with a Deep Glow finish when installed); locked, it names Trapcode Mir as the plugin needed, and the CEP panel lists it
- bug fix (string look field): a quoted number in a look field (e.g. `"glow": "0.5"` in an imported preset) was silently coerced by float() and applied — string/bytes fields are now refused plainly like bools, while ordinary numbers still work

## v0.70.0 — 2026-12-11

- AMV Looks Pack kaleidoscope (WIP): looks gain a spatial kaleidoscope field — every pixel samples its mirror twin across both centre axes, folding the frame into a four-way symmetric pattern, strength blending the fold over the grade while a flat frame stays unchanged — with a new Kaleidoscope built-in (28 built-ins now), a kaleidoscope slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Twitch (Video Copilot) joins detection — it unlocks a Twitch glitch preset (beat-synced slide/blur/scale/colour bursts on the cut, the classic AMV impact accent, with a Deep Glow finish when installed); locked, it names Twitch as the plugin needed, and the CEP panel lists it
- bug fix (numpy bool look field): a numpy boolean (np.True_) in a look field slipped past the bool guard — np.bool_ is not a bool subclass — and silently became a full-strength 1.0; it is now refused plainly like a plain bool, while ordinary numpy numbers still work

## v0.69.0 — 2026-12-11

- AMV Looks Pack swirl (WIP): looks gain a spatial swirl field — the frame twists around its centre, rotation strongest in the middle and unwinding to nothing at the corners, the seed advancing the twist so sequences keep spinning while a flat frame stays unchanged — with a new Vortex Swirl built-in (27 built-ins now), a swirl slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode 3D Stroke joins detection — it unlocks a 3D stroke preset (animated 3D stroke lines tracing the character outline / relight key, the classic AMV energy-trail accent, with a Deep Glow finish when installed); locked, it names Trapcode 3D Stroke as the plugin needed, and the CEP panel lists it
- bug fix (null look name): a null or non-string look name in an imported preset (e.g. `"name": null`) silently became a look literally named "None" — it now falls back to the plain default name, and real names are trimmed

## v0.68.0 — 2026-12-11

- AMV Looks Pack ripple (WIP): looks gain a spatial ripple field — a sinusoidal warp where rows sway sideways and columns bob gently, like the frame seen through water or heat haze, the seed advancing the phase so sequences flow while a flat frame stays unchanged — with a new Ripple Wave built-in (26 built-ins now), a ripple slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Bad TV (Rowbyte) joins detection — it unlocks a Bad TV preset (analog TV distortion: rolling bars, static and signal wobble over the relit comp, the retro AMV broadcast accent, with a Deep Glow finish when installed); locked, it names Bad TV as the plugin needed, and the CEP panel lists it
- bug fix (huge look seed): a very large seed (e.g. a nanosecond timestamp) overflowed the glitch field's hash arithmetic and crashed apply_look with a raw TypeError — seeds are now normalised into int32 range, ordinary frame-count seeds unchanged

## v0.67.0 — 2026-12-11

- AMV Looks Pack glitch (WIP): looks gain a spatial glitch field — horizontal bands tear sideways by a hash-chosen offset with red tearing a little further for the RGB-split edge, only some bands moving so the frame reads torn rather than shifted, the seed re-rolling the tear per frame in sequences while a flat frame stays unchanged — with a new Glitch Cut built-in (25 built-ins now), a glitch slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Plexus (Rowbyte) joins detection — it unlocks a Plexus geometry preset (particle points and connecting lines grown from the character alpha / relight key, the techy AMV network overlay, with a Deep Glow finish when installed); locked, it names Plexus as the plugin needed, and the CEP panel lists it
- bug fix (spatial look on a batch): applying a look with spatial fields to a batched/stack input silently graded colour only and dropped every spatial effect — it is now refused plainly with ValueError, while colour-only looks still batch for the LUT grid path

## v0.66.0 — 2026-12-11

- AMV Looks Pack speed lines (WIP): looks gain a spatial speedlines field — dark radial manga streaks rushing in from the frame edges toward a clear centre where the character sits, each sector's inner tip jittered deterministically so the lines hold still frame to frame, pure black staying black — with a new Speed Lines built-in (24 built-ins now), a speedlines slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Starglow joins detection — it unlocks a Star glow preset (star-shaped glow spikes off the brightest highlights / relight key, the classic AMV sparkle accent, with a Deep Glow finish when installed); locked, it names Trapcode Starglow as the plugin needed, and the CEP panel lists it
- bug fix (complex pixels): a complex-valued image or LUT silently graded with its imaginary part discarded (a lone ComplexWarning) in apply_look/apply_lut/write_cube — complex inputs are now refused plainly with ValueError

## v0.65.0 — 2026-12-11

- AMV Looks Pack fisheye (WIP): looks gain a spatial fisheye field — a wide-lens bulge that magnifies the centre and compresses the edges, features moving outward while the frame edges stay anchored and flat colour is unchanged — with a new Fisheye Pop built-in (23 built-ins now), a fisheye slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Form joins detection — it unlocks an Audio-reactive particles preset (particle grid displaced by the music / alpha pass, pulsing on the beat behind the staged character, with a Deep Glow finish when installed); locked, it names Trapcode Form as the plugin needed, and the CEP panel lists it
- bug fix (LUT size): make_lut rejected numpy integer sizes (np.int64) and leaked a raw OverflowError for size=inf past the ValueError callers catch — numpy integers are now accepted and non-finite sizes refuse plainly

## v0.64.0 — 2026-12-11

- AMV Looks Pack CRT scanlines (WIP): looks gain a spatial scanlines field — a cosine row profile (period scales with frame height so previews match exports) multiplies the frame, peaks lifting and troughs darkening by the same amount so mean exposure holds and pure black stays black, the retro-tube read — with a new CRT Scanlines built-in (22 built-ins now), a scanlines slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Shine joins detection — it unlocks a Light rays preset (volumetric rays streaming from the relight key light / bright pass, the classic AMV shine sweep, with a Deep Glow finish when installed); locked, it names Trapcode Shine as the plugin needed, and the CEP panel lists it
- bug fix (look grain seed): apply_look rejected numpy integer seeds (np.int64) with ValueError, breaking grain for sequence code that counts frames with numpy — numpy integers are now accepted and normalised, while bool/negative seeds still refuse plainly

## v0.63.0 — 2026-12-11

- AMV Looks Pack pixel mosaic (WIP): looks gain a spatial mosaic field — the frame is averaged into square blocks and blown back up nearest-neighbour, the pixel-art/retro-game read, block size growing with strength and frame size while flat colour and mean exposure stay put — with a new Pixel Mosaic built-in (21 built-ins now), a mosaic slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Flicker Free joins detection — it unlocks a Deflicker preset (smooth frame-to-frame brightness flicker from AI passes/relighting so the grade holds steady, with a Neat Video denoise finish when installed); locked, it names Flicker Free as the plugin needed, and the CEP panel lists it
- bug fix (LUT apply): a 1x1x1 LUT passed apply_lut's shape check and silently applied as a constant colour via negative-index wraparound, and a NaN LUT entry silently poisoned the whole frame — both are now refused plainly, like make_lut/write_cube/read_cube already did

## v0.62.0 — 2026-12-11

- AMV Looks Pack toon outline (WIP): looks gain a spatial outline field — an ink line where luminance steps sharply, cel-animation style, while flat colour and gentle shading gradients stay unlined — with a new Toon Outline built-in (20 built-ins now), an outline slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Mocha Pro joins detection — it unlocks a Planar track preset (planar-track the background plate so the staged character, shadow and rim stay locked through camera moves, with a Magic Bullet Looks finish when installed); locked, it names Mocha Pro as the plugin needed, and the CEP panel lists it
- bug fix (.cube LUTs): a carriage return or other control character in a look title split the TITLE line, so a .cube AMVFX had just written failed to read back as a bad row — titles are now sanitised of all control characters on export

## v0.61.0 — 2026-12-11

- AMV Looks Pack halftone (WIP): looks gain a spatial halftone field — a rotated manga screentone dot grid whose dots grow as the tone darkens, pure white/black unchanged — with a new Manga Halftone built-in (19 built-ins now), a halftone slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Red Giant Universe joins detection — it unlocks a Glitch / RGB split preset (beat-synced glitch/RGB-split accent over the relit comp, with a Deep Glow finish when installed); locked, it names Red Giant Universe as the plugin needed, and the CEP panel lists it (and Trapcode Particular, missed last bundle)
- bug fix (.cube LUTs): a malformed "LUT_3D_SIZE 33 44" line silently took the last token and read the file at the wrong grid size — it is now refused plainly; non-numeric rows also report as a bad .cube row instead of a raw float error

## v0.60.0 — 2026-12-11

- AMV Looks Pack anamorphic streak (WIP): looks gain a spatial streak field — bright points smear into long horizontal blue-weighted lines like an anamorphic lens, with no vertical bleed — with a new Anamorphic Streak built-in (18 built-ins now), a streak slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews and the CEP finishing-look list, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Trapcode Particular joins detection — it unlocks a Particle burst preset (particles emitted from the alpha pass on the beat, tinted with the relight key, with a Deep Glow finish when installed); locked, it names Trapcode Particular as the plugin needed
- bug fix (.cube LUTs): inline comments some exporters write ("0 0 0 # black", "LUT_3D_SIZE 33 # grid") failed the whole file as a bad row / bad size — they are now stripped before parsing (a # inside a TITLE stays part of the title)

## v0.59.0 — 2026-12-11

- AMV Looks Pack tilt-shift (WIP): looks gain a spatial tiltshift field — a sharp horizontal focus band with top and bottom falling into blur, so a real scene reads as a tiny model — with a new Miniature Diorama built-in (17 built-ins now), a tiltshift slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Element 3D joins detection — it unlocks a 3D extrude preset (extruded logo/title text lit to match the relight key, with an Optical Flares finish when installed); locked, it names Element 3D as the plugin needed, and the CEP panel lists it
- bug fix (.cube LUTs): a .cube file saved by a Windows editor carries a UTF-8 BOM, which glued itself to the first keyword and failed the whole file as a bad row — BOM files now read normally

## v0.58.0 — 2026-12-11

- AMV Looks Pack diffusion (WIP): looks gain a spatial diffusion field — soft-focus lens diffusion that melts edges and blooms highlights while flat colour stays put — with a new Soft Diffusion built-in (16 built-ins now), a diffusion slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Neat Video joins detection — it unlocks a Denoise preset (profile-based noise/grain reduction before the grade, with a Magic Bullet Looks finish when installed); locked, it names Neat Video as the plugin needed, and the CEP panel lists it
- bug fix (.cube LUTs): keyword lines were matched by prefix, so a bogus "LUT_3D_SIZES 2" or "TITLEX" line was read as the real keyword and silently reinterpreted the file — keywords must now match exactly

## v0.57.0 — 2026-12-11

- AMV Looks Pack sharpen (WIP): looks gain a spatial sharpen field — an unsharp mask that makes line art and edges bite without shifting flat colour — with a new Crisp Lines built-in (15 built-ins now), a sharpen slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Frischluft Lenscare joins detection — it unlocks a Depth blur preset (real depth-of-field driven by the AMVFX depth pass, with a Deep Glow finish when installed); locked, it names Lenscare as the plugin needed, and the CEP panel lists it
- bug fix (.cube LUTs): a second LUT_3D_SIZE line silently re-interpreted every row already read at the wrong grid size — it is now refused plainly

## v0.56.0 — 2026-12-11

- AMV Looks Pack chromatic aberration (WIP): looks gain a spatial aberration field — red/blue sampled radially apart like a real lens, fringing that grows toward the edges and vanishes at centre — with a new Prism Edge built-in (14 built-ins now), an aberration slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews, and stripped from .cube LUT export with the plain note
- third-party AE plugin integration (WIP): Twixtor and ReelSmart Motion Blur (RSMB) join detection — they unlock Smooth slow-mo (optical-flow retiming, with RSMB joining as the motion-blur finish when both are installed) and Motion blur presets; locked ones name the exact RE:Vision plugin needed, and the CEP panel lists them
- bug fix (.cube LUTs): a LUT_3D_INPUT_RANGE other than 0 1 was silently ignored, shifting every colour on apply — it is now refused plainly, like a non-default DOMAIN already was

## v0.55.0 — 2026-12-10

- AMV Looks Pack halation (WIP): looks gain a spatial halation field — the red-orange halo film gives bright areas — with a new Retro Halation built-in (13 built-ins now), a halation slider in the desktop custom-look builder, saved in custom looks forever (older custom looks load unchanged), shown in film-strip previews, and stripped from .cube LUT export with the plain note
- Character Stage controls (WIP): shadow opacity, shadow softness and rim strength — already in the engine and CLI — now have controls in the desktop Stage section and sliders in the AE CEP panel, so the auto shadow/rim can be tuned per plate instead of taking the defaults

## v0.54.0 — 2026-12-10

- AMV Looks Pack film grain (WIP): looks gain a spatial grain field — deterministic mono grain, strongest in the midtones like real film — with a new Vintage Grain built-in (12 built-ins now), a grain slider in the desktop custom-look builder, saved in custom looks forever, shown in film-strip previews, and stripped from .cube LUT export with the plain note; sequence grading seeds grain per frame so it dances instead of freezing on one pattern
- third-party AE plugin effect stacks (WIP): unlocked presets are now real stacks — Character aura is Saber + Deep Glow, Light flare gains a glow finish, Dark glow a looks finish, and so on — companions join only when their plugin is detected with a fitting effect, never duplicating the primary; the CEP panel shows the stack and applies every step to the selected layer in one undo group (all effects verified installed first, nothing applied if one vanished), and `amvfx plugins --stack` prints the full plan
- bug fix (AE panel): the Character Stage finishing-look picker is a hardcoded list that would silently miss new built-ins — Vintage Grain added, and a test now fails if the picker and the engine's built-in looks ever drift apart

## v0.53.0 — 2026-12-10

- Character Stage in After Effects (WIP): the CEP panel's Relight Studio gains a Character Stage section — pick a character cut-out and a background plate (remembered between restarts), scale/centre/feet sliders and an optional finishing look; Stage renders the composite with the auto shadow and plate-matched rim light, previews it in the panel, and imports it on top of the active comp (creating one at plate size if none is open)
- AMV Looks Pack sequences (WIP): `amvfx look frames/ -o graded/ --look "Anime Pop"` grades a whole folder of frames (natural frame order, frame_0001.png… out), with .cube LUTs too; an image-file -o or an empty folder fails plainly instead of silently doing nothing
- bug fix (plugin presets): Apply added a suite's first reported effect whatever it was — Red Giant detected via Trapcode unlocked "Looks handoff" and would have applied Trapcode Particular, and Sapphire's S_Glow unlocked Light flare. Presets now pick the effect that actually fits (flare/glow/looks by name), a suite with no fitting effect no longer unlocks the preset and says so, and the CEP panel applies the engine-chosen effect
- bug fix (looks): exporting a God Rays look as .cube warned only about glow/vignette — the note now names rays too

## v0.52.0 — 2026-12-10

- AMV Looks Pack light rays (WIP): looks gain a spatial rays field — bright areas streak downward from a source above the frame (radial bright-pass blur, screen-blended) — with a new God Rays built-in (11 built-ins now), a rays slider in the desktop custom-look builder, saved in custom looks forever, shown in film-strip previews on your own image, and stripped from .cube LUT export with the same plain note as glow/vignette
- custom presets/styles forever (WIP): single-preset export/import now has desktop UI — Export file on each custom preset, Import preset file in Presets, plus Export/Import look file in Stage & Looks — shareable single JSON files that survive updates like everything in your user folder
- bug fix (extension versions): the Blender add-on manifest and AE CEP manifest still said v0.50.0 two releases later — both now track the app version (packaging tests enforce it)
- bug fix (desktop API): importing an empty/invalid preset or look file fell through to the save path and reported a misleading "missing required field 'name'/'look'" — it now says plainly that the file is not an AMVFX preset/look file

## v0.51.0 — 2026-12-10

- AMV Looks Pack glow + vignette (WIP): looks gain spatial effects — glow (bright-pass bloom, screen-blended) and vignette (smooth edge falloff) — with two new built-ins, Dream Glow and Spotlight Stage (10 built-ins now); glow/vignette sliders in the desktop custom-look builder, saved in custom looks forever like every other field, and shown in film-strip previews on your own image
- Character Stage sequences (WIP): `amvfx stage char_frames/ plate.png -o staged/` stages a whole shot — character and/or plate as folders of frames (a still plate/alpha/depth is reused, folders match frame-for-frame and a short folder fails loudly instead of freezing), `--shadow-out` takes a folder too; output is frame_0001.png…
- bug fix (CLI looks): `amvfx look --look "My Look"` rejected your custom looks (only built-ins worked, unlike `stage`) — custom looks now apply by name, `--list` shows them marked custom, and exporting a glow/vignette look as .cube now says plainly that the LUT carries the colour grade only (spatial effects cannot live in a LUT)

## v0.50.0 — 2026-12-10

- third-party AE plugin integration (WIP): the CEP panel now detects installed plugins — Relight Studio gains a Detect plugins button that probes After Effects (`app.effects`), reports Optical Flares / Saber / Deep Glow / Magic Bullet Looks / Red Giant / Sapphire / BCC as detected or not, lists which extra presets they unlock, and names the exact plugin needed for locked ones; the last report is remembered between panel restarts
- plugin preset apply (WIP): unlocked presets get an Apply button that adds the real AE-reported effect to the selected layer (undoable, verified installed first, clear error naming the plugin if it vanished); AMVFX never guesses third-party parameter indices — tune the effect in Effect Controls. CLI: `amvfx plugins effects.json --out report.json` and `--stack <preset>` prints the apply plan
- bug fix (CEP panel): a failed engine spawn fired both Node `error` and `close`, so the completion callback ran twice (double import/status, busy flag reset mid-job) — engine runs now settle exactly once

## v0.49.0 — 2026-12-10

- Character Stage desktop surface (WIP): new Stage & Looks section — pick a character cut-out + background plate, composite preview with auto shadow and plate-matched rim light, scale/centre/feet placement controls and an optional finishing look
- Character Stage placement fix: the character is no longer stretched to the plate's exact shape — placement preserves aspect, grounds the feet, and is depth-aware (nearer = larger/lower) in the desktop app and CLI (`--scale/--center-x/--bottom-y`; `--stretch` keeps the old behaviour)
- AMV Looks Pack desktop surface (WIP): film-strip browser renders every look on your own image, one click applies it full-size and exports a shareable .cube LUT; sliders to build your own look
- custom looks forever: your own looks save in the user folder (versioned schema, validated on load, never wiped by updates or a newer file), export/import as a single file, ride along in settings export/import, and work by name in the CLI and Stage; a custom look cannot shadow a built-in name
- bug fixes: a missing field in a desktop API request returned a 500 KeyError instead of a clean 400 naming the field; `make_lut(size=None)` crashed with TypeError instead of the documented ValueError

## v0.48.0 — 2026-12-10

- Character Stage CLI (WIP): `amvfx stage character.png plate.png -o out.png` composites an alpha-isolated character (RGBA cut-out, or RGB + `--alpha` pass, optional `--depth`) onto your background plate with the auto shadow and plate-matched rim light, can finish with `--look`, and writes the generated shadow with `--shadow-out`; desktop/AE surfaces follow
- AMV Looks Pack CLI + API (WIP): `amvfx look clip.png -o graded.png --look "Anime Pop"` (or `--cube file.cube`), `--list` shows the built-ins, `--export-cube` writes a shareable .cube LUT; `GET /api/looks` serves the built-ins to the desktop app
- third-party AE plugin integration (WIP, new): detection core for Optical Flares, Saber, Deep Glow, Magic Bullet Looks, Red Giant, Sapphire and BCC via the official ExtendScript `app.effects` probe — detected plugins unlock extra presets (light flare, character aura, energy outline, dark glow, looks handoff) and locked ones name exactly which plugin is needed; `amvfx plugins effects.json` + `/api/ae-plugins/probe|detect`; CEP wiring and the effect stacks follow. No third-party code or assets are bundled
- bug fixes: a faint matte (max alpha ≤ 0.05) crashed the Character Stage shadow with an IndexError; a size-1 LUT could be written as .cube but never read back, and a .cube with a non-default DOMAIN silently shifted every colour instead of being refused; `amvfx relight --settings` with a missing/malformed/non-object file now fails with a clean error instead of a traceback

## v0.47.0 — 2026-12-10

- Character Stage (WIP, new): core engine that places an alpha-isolated character on your background plate — samples the plate for its light colour and direction, auto-generates a contact/cast shadow behind and under the character (depth-aware: nearer = darker/sharper, weighted to the feet), adds rim/back light auto-matched to the plate, depth-aware placement hints, and a composite preview; desktop/AE/CLI surfaces follow in later bundles
- AMV Looks Pack (WIP, new): colour-looks engine — lift/gamma/gain/contrast/saturation/temperature looks with 8 built-ins (Anime Pop, Soft Sakura, Neon Night, Golden Hour, Cold Steel, Mono Ink, Faded Film, Neutral), generate/apply industry-standard .cube 3D LUTs (trilinear, round-trip tested); film-strip looks browser with live previews on your clip follows
- custom presets forever: preset file is now versioned (schema v2) with automatic migration — presets saved by older versions load unchanged, a preset file from a newer version is never wiped, and single presets export/import as one shareable file

## v0.46.0 — 2026-12-10

- bug fix (Models page honesty): a partial download (`.incomplete` file, zero-byte placeholder, or a snapshot link whose blob was deleted) counted as "installed", so Generate skipped the real download and failed on the broken model — installed now requires a real non-empty file, and profile installs report per-model download progress instead of a stuck bar
- bug fixes (model discovery/install): junk Hugging Face payloads (non-object entries, string download counts, malformed tags/siblings) no longer crash discovery or repo verification; bad repo ids (`../`, URLs, spaces) are rejected before they reach a path or URL, discovery limits are clamped, a bad `limit` is a clean 400, and an unknown profile fails loudly instead of silently installing nothing
- Models page polish: gated discovered models show a disabled "accept licence on HF first" button instead of an Install that always fails, and empty filter/discovery results say so instead of showing a blank page
- bug fixes (player/changelog): a corrupt manifest fps (NaN/negative/huge) no longer breaks frame timing (falls back to 24, clamped at 240), a fractional/boolean relight frame index is rejected, and a changelog heading typed with a plain hyphen (or wrapped item lines) no longer vanishes from Latest Update / Archive

## v0.45.0 — 2026-12-10

- bug fix (Gradio app): the job summary read the old `mp4_per_pass` manifest key after the pipeline renamed it to `video_per_pass`, so every finished job crashed the summary with a KeyError — the note now reads either key and names the real container (MP4/MOV/…), and new manifests carry both keys truthfully
- bug fixes (pipeline honesty): asking for per-pass video without PNG sequences silently produced no video while the manifest claimed it did — video now encodes from a throwaway sequence in that case; a failed ffmpeg encode is warned about and no longer recorded as success (`exports.video_files` lists what actually encoded); `manifest.json` is written atomically so readers never see a half-written manifest
- bug fixes (request validation): empty/unknown/duplicate pass lists, GPU-only passes on the lite profile, unknown profile/normal-format/alpha-backend, out-of-range key/CRF/trim/FPS values and mismatched frame shapes now fail fast with the fix named — before decoding or running models — instead of silently dropping passes; NormalCrafter on an image or without the normal pass is rejected up front (not after the full generate), and a partial NormalCrafter replacement is recorded as partial in provenance; CLI shows these as clean usage errors

## v0.44.0 — 2026-12-10

- Blender 5.x fix: proper extension packaging (blender_manifest.toml, manifest + __init__ at zip root) so the add-on shows in Blender 5.2.2 LTS Preferences > Add-ons; build_zip.py builds extension + legacy zips; installer installs the extension layout into extensions/user_default for 4.2+/5.x and enables it
- AE extension overhaul (Window > Extensions > AMVFX, the .zxp panel): tabbed Generate / Import / Library / Relight Studio / Customize with modern gel-accent design; Relight Studio preview pane with drag-the-light handles, add/remove lights, per-light colour/intensity/kind, exposure, rays/glow, live preview on your clip; Import passes via folder picker plus a Library of generated jobs with clip previews; customization with accent/theme/density and a loopable clip/image panel background
- AE error root causes fixed: Windows paths no longer corrupt through the ExtendScript bridge (JSON args), install folder/Python auto-detect (venv first, no ~/AMVFX + python3 Windows defaults), engine runs via Node with streamed progress and real stderr shown in-panel, sequence imports sorted to frame_0001, built comps open in the viewer, host errors return the actual reason
- AE state-flow fix: one persisted job/output folder shared by Generate/Import/Relight/preset previews (survives panel restarts), Generate verifies manifest.json before reporting Done and auto-imports into a new comp, Import/Relight/previews default to the last job or open a folder picker instead of 'no output folder' / 'generate passes first'
- AE packaging: AE/build_cep.py rebuilds the CEP source zip; unsigned PlayerDebugMode install path and signed .zxp (ZXPSignCmd, Win/Mac) documented

## v0.43.0 — 2026-12-10

- ping-pong loop for animated lights: the keyframe move can now play out to the end values by the clip's midpoint and back again, so the last frame matches the first and the clip loops seamlessly — Loop picker in the desktop Animate section, CLI `--loop pingpong`, saved in settings/presets; a mid keyframe's position is a fraction of the outward leg
- bug fix: CLI `--end-set`/`--mid-set` rejected global fields — `--end-set exposure=1.8` (and `ambient_intensity`) now works like the settings file always allowed; `--loop pingpong` with no keyframes is a clear error instead of a silent no-op
- bug fixes (scene-planning math): NaN/inf distances, spans and depths, fractional/boolean step counts and malformed points in the camera/subject motion paths now fail loudly instead of producing NaN paths or cryptic TypeErrors; the preview picker no longer truncates a fractional index or treats a string as a gallery, and an unhashable gel name raises the documented ValueError

## v0.42.0 — 2026-12-10

- mid keyframe for animated lights: the key light can now pass through a mid pose part-way through the clip (mid azimuth/elevation/intensity/colour + where it lands) before continuing to the end values — desktop Animate section, CLI `--mid-set key.azimuth=180 --mid-at 0.5`, and saved settings/presets; easing applies per segment, azimuth takes the shortest arc on each segment, a mid with no end holds to the last frame, and fields set only at the end still animate the whole clip
- bug fixes (imported relight settings): junk or non-finite numbers, bad colours, unknown style/light-kind and out-of-range cel bands in an imported settings/preset file now fall back to defaults instead of crashing the render or poisoning it with NaN; an import listing only some lights no longer crashes an animation that names another light (the four canonical lights are always restored)
- bug fix: a pass rendered at a different resolution than the source now fails with a clear "depth pass shape … does not match the source frame" message instead of a cryptic broadcasting/gradient error; non-finite colours are rejected instead of propagating NaN

## v0.41.0 — 2026-12-10

- Blender: fade-in / hold / fade-out envelope for the rig master dimmer in one button — floor/peak values, fade-in, hold and fade-out lengths and start frame (a zero hold makes the fades meet at one peak point), sharing the fade easing and the frame-change handler
- bug fix: re-running the master-dimmer fade (or the new envelope) now replaces the old dimmer keyframes instead of leaving the previous segment in the scene
- bug fixes (geometry/keying): NaN/inf depth, normal, basecolor or frame pixels, mismatched metallic/alpha shapes, out-of-range AO power/radius, empty percentile ranges and bad despill strength now fail loudly instead of silently poisoning passes; AO output is clamped to [0, 1] and the OpenGL normal conversion no longer aliases the caller's map

## v0.40.0 — 2026-12-10

- Blender: animate the rig master dimmer — fade the whole lighting rig in/out over a chosen frame range (from/to, length, start frame, linear or smooth easing) with one button; a frame-change handler re-applies the dimmer during playback/render, since Blender does not fire property update callbacks for animated values
- bug fixes (image/video I/O): saving to a bare filename no longer crashes, failed image writes now raise instead of silently producing nothing, NaN/inf model pixels map to black/white instead of undefined values, multi-layer EXR rejects empty/mismatched/4-channel passes before writing, extreme-aspect resizes keep at least 1px height, video capture is always released, bad fps is rejected, JPEG quality is clamped
- bug fix: job-history table escapes pipes/newlines in filenames and folders and tolerates corrupt entries instead of breaking the table or crashing

## v0.39.0 — 2026-12-10

- keyframed lights over time: animate the key light across the clip — start is the current sliders, end azimuth/elevation/intensity/colour set in the new Animate section (linear or smooth easing, azimuth takes the shortest arc across 360°); scrubbing the player previews the light at that frame, the render interpolates per frame, and the animation is saved in relight_settings.json and custom presets
- CLI: `--end-set key.azimuth=90 --easing smooth` keyframes any light from the command line
- bug fix: CLI relight crashed on the first frame (progress callback took one argument, the relight job passes message + fraction); imported relight settings with junk lights/animation entries are now cleaned instead of crashing the render

## v0.38.0 — 2026-12-10

- drag-the-light: a ☀ handle on the Anime Relight preview — drag it (or focus it and use arrow keys, Shift for bigger steps) to set key azimuth/elevation; it drives the same sliders, so live relight, custom presets and renders stay in sync
- bug fix: drag-and-drop clip onto the player was broken on the shipped Electron 33 (File.path was removed in Electron 32, so drops fell back to the bare filename) — paths now come from webUtils.getPathForFile via the preload bridge, with an honest Browse… hint if a drop cannot be read
- bug fixes: a job that fails to start marks its progress bar as failed instead of spinning, double-clicking Generate/Update/install no longer starts duplicate jobs on the same bar, a failed update check no longer reports the engine as unreachable, turning Live relight off hides the stale relit overlay, rapid clip/frame switching cannot show the previous pick, and the Hugging Face discovery error is HTML-escaped like the rest

## v0.37.0 — 2026-12-10

- security/robustness: renderer HTML-escapes all untrusted text (custom preset names, imported settings, extension manifests, Hugging Face discovery, update notes, changelog) instead of injecting it raw into the page
- player/pickers/settings: switching clip/sequence stops the previous playback timer, cancelling a file/folder picker no longer wipes the current value (relight folder pick now also loads the sequence), settings saves send only the changed patch so they cannot clobber fields updated meanwhile, job polling gives up cleanly if the engine dies instead of spinning forever
- Electron shell: single-instance lock (second launch focuses the window), macOS re-activate restarts the engine sidecar it killed on window close, engine start settles once with a cleared timeout, IPC requests time out instead of hanging
- API: non-object JSON bodies return 400 instead of 500, progress percents clamp to 0-100, live-relight preview PNG is written atomically so scrubbing never reads a half-written frame, HEAD requests answered for media probes

## v0.36.0 — 2026-12-10

- updater hardening: zip-slip guard on update archives, archive verified as AMVFX (VERSION + amvfx/) before anything is touched, payload swap now backs up each item and rolls back on failure instead of delete-then-copy, "0.35" vs "0.35.0" no longer offers a phantom update, corrupt schedule settings and a bare --app-dir no longer crash
- settings safety: values validated/clamped on load and save (bad theme/accent/crf fall back instead of breaking the UI or encoder), settings and custom presets written atomically so a crash cannot truncate them, preset name/value guards
- settings export/import: one JSON with settings + custom presets (Settings page buttons + API), validated on import; partial settings saves no longer reset other preferences to defaults

## v0.35.0 — 2026-12-10

- bug fixes: API GET errors return JSON instead of dropping the connection; bad/oversized request bodies rejected; invalid Range requests (negative, zero-suffix, past EOF) return 416; finished-job registry bounded so long sessions do not leak; pass-name path traversal in job-frames blocked
- player: keyboard shortcuts actually wired (Space was promised in tooltips but did nothing) — Space play/pause, arrows step a frame, Shift+arrows 10 frames, Home/End, M mute, L loop, F fullscreen, ignored while typing; typed clip paths preview after a pause instead of reloading the video on every keystroke; play button reflects real playback state when play() is rejected
- Models page: 5 verified additions (Depth Anything 3 Small + Mono Large Apache-2.0, Lotus Depth/Normal D v1.1 Apache-2.0, BEN2 Base MIT — licences/repos checked 2026-12-10; DA3 Large/Giant CC-BY-NC and BEN3 DINOv3 terms deliberately excluded), discovery terms updated, filter box for the library

## v0.34.0 — 2026-12-10

- fixed preview player: HTTP Range streaming so uploaded clips actually play and seek, drag-and-drop clip onto the player, codec error message that says the fix
- auto restart and reopen after updating (5s countdown)
- Latest Update tab and full Update Archive tab, changelog from v0.1.0 to today
- 5-minute bundle loop: continuous bug-fix and improvement bundles

## v0.33.0 — 2026-12-11

- small-size icon mark
- motion/accent customization, Fusion/Nuke layouts

## v0.32.0 — 2026-12-10

- preview player with live relight
- model library + HF discovery + auto-install
- export format settings

## v0.31.0 — 2026-12-10

- progress bars (async jobs with stage+percent) and AMVFX icon everywhere (Electron
- favicon
- brand
- shortcut)

## v0.30.0 — 2026-12-10

- Electron desktop app with nav-pane UI
- themes/customization
- extensions (AE/Blender/DaVinci)
- installer GUI
- scheduled auto-update preserving models/venv/settings/presets

## v0.29.0 — 2026-12-10

- preset previews rendered on the user's own clip (app gallery + AE panels)

## v0.28.0 — 2026-12-10

- relight light types/spot cone, Anime vs Realistic style, Look contrast/glow
- depth Levels

## v0.27.0 — 2026-12-10

- Anime Relight with ALL passes (app + AE ScriptUI/CEP + CLI)
- presets and settings

## v0.26.0 — 2026-12-10

- rig master dimmer
- bulb glow scales with dimmer
- docs

## v0.25.0 — 2026-12-09

- lighting presets set the lamp gels too
- gel-section stale Point-light fix
- docs

## v0.24.0 — 2026-12-08

- gel colours for the two practical lamps
- own glow material per lamp
- docs

## v0.23.0 — 2026-12-07

- animate second practical lamp on floor arc with back wash
- bug-fix audit
- docs

## v0.22.0 — 2026-12-06

- second practical lamp behind the plate
- clear-prefix bug fix
- docs

## v0.21.0 — 2026-12-05

- named lighting presets (Interview/Music video/Noir)
- bug-fix audit
- docs

## v0.20.0 — 2026-12-04

- gel colours for the key/fill/rim lights
- bug-fix audit
- docs

## v0.19.0 — 2026-12-03

- gel colour for the two background washes
- bug-fix audit
- docs

## v0.18.0 — 2026-12-02

- second background wash from the other side, Gradio pin 6.33.0
- docs

## v0.17.0 — 2026-12-01

- animate the practical lamp on a floor arc with the wash
- stale lamp-arc datablock fix
- docs

## v0.16.0 — 2026-11-30

- visible practical lamp in frame
- stale-arc removal on static re-place
- docs

## v0.15.0 — 2026-11-29

- background light on its own arc
- completing the four-point rig

## v0.14.0 — 2026-11-28

- back/rim light on its own arc
- completing the three-point rig

## v0.13.0 — 2026-11-27

- fill light on its own arc
- re-add-clears-animation fix
- docs

## v0.12.0 — 2026-11-26

- animate the key light along an arc
- path-rebuild animation fix
- docs

## v0.11.0 — 2026-11-25

- animate the subject along its subject path, Blender Export zip rebuild fix
- docs

## v0.10.0 — 2026-11-24

- Blender subject path overlay
- motion-path start-distance fix, Blender Export README verification refresh

## v0.9.0 — 2026-11-23

- Blender camera animation on motion path, Gradio security pin
- app header + docs

## v0.8.0 — 2026-11-22

- Blender motion-path overlay
- add-on version fix
- app scene-planning line

## v0.7.0 — 2026-11-21

- Blender key-light direction overlay
- installer prefs fix
- job note names chroma alpha

## v0.6.0 — 2026-11-20

- chroma keyer, Blender depth-layer stage
- gallery Download All
- quickstart GIF/screenshots

## v0.5.0 — 2026-11-19

- pipeline smoke test, Blender ground plane
- depth-map 3D lighting guide
- job summary shows output folder
- paths-with-spaces re-audit clean

## v0.4.0 — 2026-11-18

- installer repair mode, Blender camera-from-plate, AE layer in/out trim, ONNX session cache
- paths-with-spaces fixes

## v0.3.0 — 2026-11-17

- per-pass preview zoom
- updater changelog, AE comp naming

## v0.2.2 — 2026-11-16

- UI job history - remember recent jobs (input
- profile
- passes
- output folder) in ~/.amvfx/history.json and list them in a 'Recent jobs' accordion; new amvfx/history.py + tests/test_history.py

## v0.2.1 — 2026-11-16

- AE panels take the selected timeline clip as source (footage file
- or comp rendered via render queue); roadmap restructured - ideas pool open to the daily job
- integrations polish track, Blender body-interaction vision reference

## v0.2.0 — 2026-11-15

- in-app updater (check + update in place from GitHub)
- desktop-shortcut installer option + launcher
- docs/ROADMAP.md (approved backlog + consideration-only tools)

## v0.1.0 — 2026-10-30

- open-source VFX passes generator (lite ONNX profile + GPU Marigold profile, EXR/PNG/MP4 export, Gradio app, Blender loader)
