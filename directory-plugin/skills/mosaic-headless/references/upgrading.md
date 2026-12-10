# Upgrading the plugin: what 1.0.7 → 1.0.8 → 1.0.10 → 1.0.11 → 1.0.12 → 1.0.13 → 1.0.14 did to the data, measured

> Directory edition: commands that mention `tools/` need the full edition (`npm` package `mosaic-headless`); this folder ships reference files only. The `wp` commands run on your WordPress host; how you reach it is up to you.

A Mosaic plugin update is two events, not one. The files change when WordPress
installs the package; the DATA changes only when Mosaic's own upgrade flow has
walked its milestones, and until it has, the site is in a state nothing in this
skill can talk to: the editor namespace (`/wp-json/mosaic/v<version>`) is not
registered at all. Only `mosaic/<dataVersion>/<version>/upgrade` answers.

Everything below was done to the test site this skill was built on - a real
1.0.7 theme with the worked example (1,286 nodes), the WooCommerce account page,
the nineteen Elementor conversions and every probe master on it - and then
every sweep was re-run against the result.

## What the server must have, and moving a site

`SystemRequirements.php` refuses to run without PHP ≥ 8.2, WordPress ≥ 6.9 (the
official docs page still says 6.5; `defines.php` says 6.9), the `zip`, `dom` and
`curl` extensions, `gd` built WITH WebP, and a MySQL-family database - `DB_ENGINE`
sqlite is refused. The docs add fileinfo, MySQL 8 / MariaDB 10.6 and a 256M
`memory_limit`, which the plugin does not check itself. The folder must be
`wp-content/plugins/mosaic/`.

Mosaic writes to `uploads/mosaic/` - `tmp/` for imports and thumbnails, falling back
to `get_temp_dir()/mosaic/` (so `WP_TEMP_DIR`) only when uploads is not writable, and
`submissions/<id>/` for form uploads - each behind a deny `.htaccess`. Copy that
folder when moving a site. Uninstalling drops the tables and deletes it.

Moving to a new domain with a search-and-replace: node `data` is stored with
`json_encode` and no `JSON_UNESCAPED_SLASHES`, so an absolute URL sits in the table as
`https:\/\/old.example`, and a replace for `https://old.example` misses it (read from
source, not measured). `wp-attachment://` image paths carry no domain and need
nothing. The licence is bound to the domain, and Mosaic → Settings (API keys) lives
in `wp_mosaic_settings`, which a theme ZIP does not carry.

## Driving the upgrade from outside wp-admin

```
python tools/data_upgrade.py mk.json --status
  editor running    : - (data upgrade pending)
  upgrade namespace : mosaic/1.0.8/1.0.8

python tools/data_upgrade.py mk.json
  processing 4426b1d4, 6 milestones
  clone                ok  (1 call, 4.0s)
  backup               ok  (5 calls, 20.8s)
  1.0.8                ok  (8 calls, 35.2s)
  restore              ok  (1 call, 1.5s)
  set-data-version     ok  (1 call, 1.3s)
  replace-plugin       ok  (1 call, 1.8s)
  done - https://<site> now serves v1.0.8; mk.json version set to 1.0.8
```

Three things about that route worth knowing before you call it:

- **It is the same milestone protocol as the theme ZIP flow** (`theme_zip.py`):
  POST once to Start, then POST `{processingID, milestoneID}` until `isCompleted`.
  `data_upgrade.py` reuses `Flow` from `theme_zip.py` for exactly that reason.
- **It refuses to start without `siteID`** (`Missing siteID`), even on a single
  site. `1` is the blog ID there; the tool sends it.
- **The upgrade namespace stays registered after the upgrade.** Its presence means
  nothing. The signal that Mosaic is running again is the versioned
  `mosaic/v<version>/pluggable/endpoint` namespace in the REST index - the editor
  namespace itself is a regex (`mosaic/v(?P<mosaicVersion>...)`) and cannot be
  read for a version.
- **`wp plugin install <zip> --force` may not replace the plugin.** WordPress
  installed the 1.0.8 package beside 1.0.7 as `mosaic-next`, inactive, because the
  slug it derived did not match. Deactivate, move the folders, activate: the
  files were then 1.0.8 and the data still 1.0.7, which is the state the tool
  above expects.

The plugin clones every table before touching it, works on the clones, and swaps
at the end (`MilestoneRestore`), so a tick that dies mid-way leaves the live
tables alone. Back up anyway: `wp db export --tables=<the 23 mosaic tables>`.

## What the migration rewrote

Read off `MosaicUpgradeRunLayer/Upgrades/Upgrade-1.0.8.php` and confirmed on the
rows afterwards.

**Four tables renamed** (the clones are renamed, last batch of the file):

| 1.0.7 | 1.0.8 |
|---|---|
| `mosaic_element_classes` | `mosaic_variants` |
| `mosaic_sub_classes` | `mosaic_variant_sub_classes` |
| `mosaic_utility_classes` | `mosaic_universal_classes` |
| `mosaic_utility_sub_classes` | `mosaic_universal_sub_classes` |

Still 23 tables (22 in the schema plus `mosaic_locks`); 210 columns rather than
206, because four tables gained an `emittedName` column - a write-only projection
of the class or custom-property name each row emits, with a per-theme UNIQUE
index. Two classes in one theme can no longer emit the same spelling. The column
is declared `CHARACTER SET ascii COLLATE ascii_bin` so the index fits a 4K
InnoDB page; the source comments explain why at length.

**The stored discriminators inside `data`** - the keys the identifier renames had
deliberately skipped so they could move once, with a migration:

| where | 1.0.7 | 1.0.8 |
|---|---|---|
| node `style` key | `elementClass` | `variant` |
| node `style` key | `utilityClasses` | `universalClasses` |
| node `style` key | `defaultClass` | `defaultStyleSelector` |
| `defaultStyleSelector.type` | `elementClass` / `subClass` / `utilityClass` / `utilitySubClass` / `custom` | `variant` / `variantSubClass` / `universalClass` / `universalSubClass` / `local` |
| interaction trigger / target `type` | the same four | the same four |
| `parentType` column on the two sub-class tables | `elementClass`, `subClass`, `utilityClass`, `utilitySubClass` | `variant`, `variantSubClass`, `universalClass`, `universalSubClass` |
| style-state property, nodes AND every class row | `customStyles` | `customDeclarations` |
| REST resource in checkout / commit envelopes | `elementClass`, `subClass`, `utilityClass`, `utilitySubClass`, `elementClassMeta` | `variant`, `variantSubClass`, `universalClass`, `universalSubClass`, `variantDefinition` |
| REST route | `/elementClassMeta` | `/variantCatalog` |

`ValidatorTargetDetails` accepts only the new spellings and DROPS what it does
not recognise, which is why the interaction rows are walked too: a class-level
interaction with a stale discriminator would quietly lose its trigger.

**Class names became a naming system** (`ClassNameHelper.php`; the source calls
it WYSIWYG class names). Every class, sub class and variant sub class had its
freeform name folded into a canonical segment: transliterate, lowercase, replace
anything outside `[a-z0-9_-]` with `-`, collapse runs, cap at 60 characters, fold
the size scale (`s`→`sm`, `m`→`md`, `l`→`lg`, `xxs`→`2xs` … `xxxxl`→`4xl`),
dedupe published siblings with `-2`, `-3`. A root segment may not start with a
digit or with the reserved `m-`. A name that sanitizes to nothing becomes
`class`. The hidden `cssClass` override is cleared, but an emittable value is
kept as `data.legacyClassName` so the class still emits it as an extra selector.

**The catalog grew by one.** Badge, which used to be a sub-class tree under the
Button variant, is its own variant (`1d964ef1-…`, `m-badge`); the legacy tree is
left in place because existing pages point at it. 152 entries in
`data/variants.csv`, 151 before.

## What changed in the delivered page

This is the part no row tells you about, and the part that broke something.

```
1.0.7   <div id="x" class="M_EL4 M_EL_Div">            .M_EL4{...}
        <div class="M_EL7 M_EL_Text M_EL_WYSIWYG">
        h2,.M_EL_Text__Heading2{...}
        <div class="M_EL_AccordionItem M_EL_AccordionItem--opened">

1.0.8   <div id="x" class="m-div _e">                  ._e{...}
        <div class="m-text m-wysiwyg _h">
        h2,.m-heading-2{...}
        <div class="m-accordion-item m-accordion-item--opened">
```

- The per-element class is `_` + a base-38 token (`ElementTokenHelper`:
  alphabet `a-z0-9-_`, so `_a` … `_9`, `_-`, `__`, then `_ba`). Single-case on
  purpose: a shortcode that echoes before the doctype drops the page into quirks
  mode, where class matching is case-insensitive, and `a`/`A` would share one
  local style block. It comes LAST in the class list now; it came first.
- The type class is `m-<type>` (`m-div`, `m-section`, `m-menu-link`, `m-code`),
  and a variant that renders its name adds it (`m-heading-2`). 113 of the 152
  catalog entries render one; the rest (Body, HTML, the Gutenberg mirrors, the
  accordion content inner) are matched by selector only. `renders_class` in
  `data/variants.csv`.
- State classes moved with the type classes: `m-accordion-item--opened`,
  `m-dropdown--opened`, `m-navbar--opened`, `m-menu-link--current`,
  `m-dropdown-toggle--current`, `m-tab--active`, `m-slider-arrow--hidden`.
  `data/style-states.csv` carries the new selector templates.
- The `<mosaic-*>` custom elements, the `mosaicInteractions` payload, the
  `wp-theme-mosaic-1-1-<themeID>` body class and `body{opacity:0}` are unchanged.

The worked example's loop window opens by toggling the accordion and styling
`#mk-plate-item.M_EL_AccordionItem--opened{position:fixed;inset:0;…}`. After the
upgrade the migration had rewritten every row it owns, the page served with HTTP
200 at the same size, the tap did toggle `aria-expanded` - and the panel did not
enlarge, because the class the selector named no longer exists. Nothing in the
plugin reports that; `verify_loop.py` OPENS (186x161 → 1920x900) is what saw it.
The selector now reads `m-accordion-item--opened`, and the lesson is in
`references/facts.md`: any CSS that names an emitted class is coupled to the plugin version.

## What did not change

Re-extracted from the 1.0.8 source and diffed against 1.0.7: 122 node types, the
same 122 placement rules, 10 default structures, 74 dynamic variables, 12
interaction triggers, 22 animatable properties, 207 pluggable IDs, 53 style
states (12 templates re-spelt for the new class names), 98 style properties with
one renamed. Node properties went from 181 to 182: `button` gained `inactive`
(integer, `ValidatorInteger|ValidatorIntegerAsString`) and its emitted attribute
list gained `type`. The REST surface is 114 routes either way, one swapped.
The seven failure modes measured before are all still there, and the eighth is
this file.

## Re-verifying after an upgrade

The order that worked, and why each step is there:

1. `data_upgrade.py --status` until the editor namespace is back; set `version`
   in every config (the tool does it for the one it was given).
2. Re-extract from the new source tree and diff `data/*.csv` - the source says
   what was renamed before any sweep has to discover it.
3. `capture_live.py` for the routes, the catalog and the columns.
4. Rebuild the worked example (`build_site.py`) - the first real write through
   the renamed vocabulary, and the page has to come out byte-for-byte the same
   apart from the tokens. It did (235,105 bytes, 1,286 nodes).
5. `verify_loop.py`, `probe_accordion.py`, `sweep_node_types.py`,
   `sweep_style_states.py`, then the rwd and browser passes. The loop check is
   first because it is the one that failed.
6. The ZIP round trip last - and prune the theme first. 223 accumulated masters
   (98,261 nodes, 25 of them bound) made the 1.0.8 import time out at nginx's
   five-minute upstream limit during `createTemplates`; at 25 masters and 8,608
   nodes it finished in under two minutes and `theme_zip_compare.php` passed
   22 of 22, the four renamed tables included.

## 1.0.9 → 1.0.10

**Getting the package.** The update shows in wp-admin, but its package is
`private-mosaic-pro://releases/stable/Mosaic-pro-plugin-stable-1.0.10.zip`, which
`wp plugin update mosaic` could not fetch on an unlicensed install ("No plugins
updated (1 failed)", and a second run claiming "already updated" while the version
still read 1.0.9). Two downloads labelled as the new release were 1.0.9 byte for
byte - one only the inner `Mosaic/` namespace folder. **Check `Version:` in
`mosaic.php` before installing anything**, and diff the tree against the old one: a
real 1.0.10 has `Mosaic/NodeTypes/Popover/`. The real package unpacked to a folder
named `mosaic-next/`; it is installed by renaming it to `mosaic` in place of the old
folder, then **chmod** (directories 775, files 664 - the zip's `drwx------` served
every asset as 406), then `tools/data_upgrade.py`, whose six milestones took about
seven minutes on this theme.

**What the migration rewrote.** One thing: scroll-depth interactions. The type
used to have a single generated action slot named after itself, `scrollDepth`; it
now declares `reached` and `returned`, and the migration moves stored actions (and
a `completedAfter: "scrollDepth"`) to `reached` across `mosaic_nodes` and the four
class tables. No table changed shape (`Schema-1.0.10.php` lists the same tables).

**What changed in the delivered page.** The modal host gained `popover="manual"`
and opens into the top layer; `dialog.open` is always false and the controller has
`requestClose()` instead of `close()`. Every tool that decided "is it open?" from
`dialog.open` read every modal as closed afterwards - the dialog lab reported 18 of
33 failures that were all the verifier's. `references/dialog-and-triggers.md` has
the measured table.

**Re-extracted from the 1.0.10 source and diffed against 1.0.9:** one node type
(`popover`, 129), five node properties (196), one data class (126), one placement
rule (129), one style state (`___popover--flipped`, 54), one interaction trigger
(`popover`, 16), twelve pluggable IDs (261 - the three popover actions and their
groups, the trigger and its slots, scroll depth's two new slots), the date
comparator's operators (`after-or-equal`, `before-or-equal`) and gradient stop
positions accepting units (`references/styling.md`). The 115 editor routes are the
same 115. Every demo verifier was re-run on the result and passes; the full node
sweep was run for the types 1.0.10 added or that had never been swept
(`popover`, `fieldset-legend`, `fieldset-content`, all RENDERED), the other rows
are the 1.0.9 sweep.

**The sweep had stopped measuring anything, and nothing said so.** It read `/`,
which stopped being the post archive when the site got a static front page; every
type, a plain `div` included, came back COMMITTED. It now reads `sweepPath`
(default `?post_type=post`) and refuses to run unless a plain div renders there.

## 1.0.10 → 1.0.11

**Getting the package.** This time `wp plugin update mosaic` fetched
`private-mosaic-pro://…/Mosaic-pro-plugin-stable-1.0.11.zip` and installed it:
"Mosaic 資料版本與目前安裝的版本相同。正在取代外掛..." / "Updated 1 of 1". The
folder came out with the right permissions, so no chmod was needed. Back up first
anyway: `wp db export ~/private_html/pre-1011.sql` and a copy of the old plugin
folder.

**No data migration.** The header reads `Version: 1.0.11` but `Data Version: 1.0.10`,
`MOSAIC_SITE.dataVersion` stays `1.0.10`, and the editor namespace answered as
`/wp-json/mosaic/v1.0.11` straight after the swap. No table changed shape (the same
23 tables / 210 columns), and the 115 editor routes are the same 115.

**The Free/Pro split was turned round.** Read off the directory layout, as the
`edition` column always has been:

- the form system (forms, fields, steps, captchas), the slider and tabs, 49 types
  in all, moved OUT of `Mosaic/NodeTypes/Pro/`;
- `modal`, `modal-overlay`, `modal-window` and `popover` moved IN; `code` stays.

So 1.0.11 has 5 Pro-only types instead of 48. A Pro-only type now keeps its slug,
`canBeParentFor` and `canBeNestedChildFor` on a shared `*TypeFactoryAbstract`
outside `Pro/`, the Pro factory adds the behaviour, and the Free build registers a
locked stand-in from the same abstract (`LockedNodeTypes`, stripped from the Pro
package).

**That split hid four types from every extractor.** The slug is now `self::TYPE`
on the abstract, not a string literal in the concrete factory's constructor, so
`modal`, `modal-overlay`, `modal-window` and `popover` vanished from
`node-types.csv`, and `code` with them (124 rows instead of 129). Nothing errored.
`extract_node_types.py` now resolves `self::TYPE` and inherits a slug from the
abstract, and `extract_placement.py` / `extract_default_children.py` share that
lookup (`factory_slugs()`). Reading the abstracts also corrected four rows that
had been wrong since they were first extracted: `dropdown-wrapper`,
`dropdown-wrapper-wide` and the two slider arrows say `return true` in
`canBeParentFor` on their abstract, so they are `any`, not `none`. The arrows'
`canBeNestedChildFor` (inside a slider or its navigation) is now recorded too.
Every extractor run against the 1.0.10 tree reproduces the committed 1.0.10
tables, apart from those four corrected rows.

**Re-extracted and diffed against 1.0.10:** `@VAR('slider/count')` (75 variables);
`textAlign` accepts `inherit`; the `exitIntent` trigger moved from the "Page &
scroll" group to "Mouse"; a `Popover` variant (`m-popover`, 157 variants, live);
pluggables 261 → 285: the `scrollTo` interaction action (with its `px` / `%` / `vh`
offset units), the `kit` form action and its `kit_fields` endpoint, a
`configurableMetaBoxModel` dynamic source, a `term_variable` endpoint, and the
Mailchimp / MailerLite endpoints moved under `Endpoints\Pro`. Node properties
are the same 196 (the rows moved edition with their types).

**Text runs stopped printing HTML.** `WysiwygTextNodeMResource` now escapes `<` and
`>` in a `wysiwyg-text` run on output (`getEscapedText()`, NEXT-5875; `&` is left
alone so entities still work). A run carrying `<strong>` or `<br>` - a natural thing
for a conversion script to emit - prints the tags as text. Measured on the demo site:
`A<strong>B</strong>C<br>D` delivered as `A&lt;strong&gt;B&lt;/strong&gt;C&lt;br&gt;D`,
while sibling `wysiwyg-span`, `wysiwyg-linebreak` and `wysiwyg-link` nodes delivered
`<span class="m-span">`, `<br>` and `<a class="m-inline-link" href>`. None of the
demo pages used inline tags, so every verifier above still matched; it was a client
migration from Elementor that hit it, and fixed it by emitting the inline nodes.
`build_page.py` used to let `b|i|em|strong|br|span|a|code|sup|sub` through; it now
refuses every tag in a run. `from_elementor.py` was the worst case: it put a text-editor
widget's whole HTML into one run, so every converted paragraph came out as
`&lt;p&gt;…&lt;/p&gt;` on 1.0.11 - the demo site's old conversions show 57 to 88 literal
tags per page. It now parses the HTML with `tools/inline_html.py` into `text` / `list`
nodes with span, link and line-break nodes inside; pages converted before the fix
have to be converted again. `wysiwyg-link`'s `url` also gained `ValidatorURLAllowed`
and is printed through `Filter::escURL`.

**SEO plugins read the render.** `Compatibility/WordPress/Integrations/Seo/`. On
the post edit screen, the template body's HTML is handed to Yoast's and Rank Math's
analysis (`rank_math_content`), with the Content element's slot replaced by a live
marker so the text being typed is analysed in place. Rank Math's link counter
(`rank_math/links/content`) gets the render instead of the empty `post_content`.
SEOPress and Slim SEO have their own adapters. A Mosaic page no longer scores as
empty. Limits the official docs state: SEOPress needs 10.1 or later; All in One SEO
is not supported, and neither is Yoast's link counting; the master (header and
footer) is left out of what is analysed; and XML sitemaps do not list images placed
in Mosaic content.

**Re-verified on the live site:** `popovers` 37/37, `component-wall` 26/26,
`form-surface`, `content-loop` 15/15, both sliders, `tokens`, `navigation` 27/27
and `mobile-audit` 68 findings. Every one came out byte-identical to the 1.0.10
CSV, except the navigation page sizes, which moved by a few bytes.

**The node sweep can wreck its own master.** The `document` probe (COMMIT_502 on
1.0.10 as well) left a nested `document` in the sweep master, and from then on
every `masterDocumentInstance` GET reset the PHP worker (nginx: "recv() failed
(104: Connection reset by peer)"), so the run stopped after twelve types. Earlier
runs had left `master-root`, `styleguide-root`, `component-root` and
`template-internal` probes under the parent div as well. Delete everything under
`parentNodeID` (the master is back to its 7 baseline nodes), and sweep `document`
on its own, or not at all. Also, the parent is the FIRST div by `ordering` (what
`--setup` picks); a config rebuilt by hand with another div sends the probes there.

## 1.0.11 → 1.0.12

**Getting the package.** `wp plugin update mosaic` again: "Updated 1 of 1", the
right permissions, and `MOSAIC_GLOBAL.dataVersion` / `MOSAIC_SITE.dataVersion` read
`1.0.12` on the first look afterwards. **The data upgrade now runs on its own, in
the background** (`MosaicUpgradeLayer/BackgroundUpgrade`); nothing had to be driven.
`wp plugin list` printed `1.0.11` once, straight after the update, before the
header read back as 1.0.12 - check `Version:` in `mosaic.php`, not the first list.
Backups: `wp db export ~/private_html/pre-1012.sql` and a copy of the old folder.
No duplicate roots afterwards (the health SQL in references/facts.md: 0 groups, 155 roots).

**What the migration rewrote: the Select split** (`Upgrade-1.0.12.php`, NEXT-4757,
written for 1.0.8 and carried forward). The native `select-input` / `select-option`
pair is gone. Every stored `select-input` became one of two things:

- `multiple`, or `size` > 1 → **`listbox`** > `listbox-option` - the native
  `<select class="m-listbox">`, whose option is still a leaf with a `text` property;
- anything else → the new **`select`**, written out as the factory defaults:

```
select                      nameAttribute, required, defaultValue; the root keeps width + font
  select-toggle             <button role=combobox> - the visible box, the field chrome moved here
    select-placeholder      > text (Inherited text) > wysiwyg-text   "Please choose an option"
    icon                    the chevron SVG
  select-options            <div role=listbox>
    select-option           value, selected; label is a CHILD: text > wysiwyg-text
```

Delivered as `<mosaic-select class="m-select">`, plus a hidden
`<input class="m-select-input" name=…>` that carries the value into the
submission. The field's invalid / focus-visible state selectors grew a
`.m-select-toggle[aria-invalid="true"]` arm, because the hidden input is never
`:user-invalid` - a submit with nothing picked marks the TOGGLE instead. Old
`___select-input-option*` states became `___listbox-option` on the List box path and
`___select-option--active` (from a hover) on the Select path; the rest were dropped.
An empty-valued first option survived the migration as an ordinary option; the
skill's form builder (`sites/_forms.py`) now turns it into the placeholder instead.

**Re-extracted and diffed against 1.0.11:** 134 node types (+7 Select / List box,
-2), 201 node properties, 131 data classes, 134 placement rules, 27 default
structures (`select` and `select-toggle` heal their children in), 60 style states
(`___select--opened`, three option states, `___listbox-option`),
`gridRow/ColumnStart/End` moved under a `CSSGridChildPositionPropertyFactory`, and
the `pointerMove` trigger's description gained touch. Pluggables are the same 285.
`check_tables.py`: every source table matches a fresh extraction.

**Re-verified on the live site:** `form-surface` 23/23 (the select opened, picked by
click and by keyboard, required refused), `component-wall` 27, `content-loop` 15/15,
`popovers` 37/37, `tokens` 15/15, `dialog-form` 49/49, both sliders 15/15,
`tutorial-recipes` 16/16, the interaction sweep unchanged (the editor-shape
candidates still BIND), style states 39 COMPILED of 40 probed, and the seven new
node types all RENDERED. The 406s some posts return are older than the upgrade:
those posts have no Mosaic template (`TemplateNotFoundException`).

**Two traps hit while doing it, both ours:**

- Rebuilding ONE page with `build_site.py` re-fills every component, which re-keys
  their inner nodes (`references/design-system.md`); the other pages that place a
  component keep overrides keyed to the old IDs and fall back to the defaults -
  three identical "專案" cards. Build every page that places a component in the
  same run as the page you changed.
- `verify_recipes.py --post` binds the recipes template to THAT post. The example
  command said `--post 21`, which on this site is an unrelated probe page; its
  content was replaced and `/probe-recipes/` kept serving an older build. Look the
  ID up first.

## 1.0.12 → 1.0.13

Released 2026-11-17. Read from the Pro package and diffed against 1.0.12.

**On the live site (2026-11-17):** `wp plugin update mosaic` -> "Updated 1 of 1",
directory permissions normal, `dataVersion` still 1.0.12. Health check over every
published page, throttled to 1.5 s a page because the host was loaded: 90 of 90
answered as before (88 × 200, the front page's own permalink 301, checkout 302),
no page's size moved more than 1.25%, Mosaic markup present on the same pages.
No duplicate roots before or after (0 groups, 238 roots). The demo verifiers and
sweeps have not been re-run on 1.0.13 yet.

**No data migration.** `defines.php` says `version 1.0.13`, `dataVersion 1.0.12`.
Minimums in `defines.json`: PHP 8.2, WordPress 6.9.

**Re-extracted** (`check_tables.py`: every source table matches):

| table | change |
|---|---|
| node types, properties, placement, default children, style properties, states, interactions | unchanged |
| `dynamic-variables.csv` | `@VAR('site/timestamp_gmt')` added; `site/timestamp` is now labelled "Local timestamp", `user/user_registered` "Register datetime GMT" |
| `pluggables.csv` | +20: the ACPT integration (option pages, tables as a dynamic source, its filter subjects and `random` order) and `date` / `time` meta comparators |
| node type labels | `Select` and `Toggle` are now `esc_html_x()` with a context; `extract_node_types.py` reads the `_x` form |

**Translation.** The zh_TW strings now carry the designer glossary (內距, 外距,
邊框, 圓角, 懸停, 斷點, 摺疊面板, 頁籤), and Fixed / Select / Snap / Toggle /
Scale down each have a msgctxt (the form element Select is 下拉式方塊).
`data/terms-zh.csv` maps both the 1.0.13 and the 1.0.9-1.0.12 wording.

**Changed in PHP, not yet measured:** interaction and action uuids are re-mapped
when a document is copied (`InteractionDataSub`, `ActionDataSub`), which matters to
`theme_zip.py` and duplicate; ACF date / time values and ACPT tables in loops and
conditions; length-validation messages.

**Changelog items that live in the editor (JS) and need a live measurement before
the skill can write them:** new collection-variable types (background / gradient,
box shadow, text shadow, nested variables; font size and line height take a
variable); the List element's Vertical / Horizontal / Ordered / Unordered classes;
pageLoad delay; the scroll-direction offset; Slider / Tabs / Dropdown / Accordion
interactions (the trigger ids were already in 1.0.12's source); Hide / Show in
Editor actions; the accordion "all open" option; Style Guides renamed External
Styles, with Gutenberg Styles. The dynamic-data function "renames" (`@FIND_IMAGE`
...) change the docs, not the evaluator: the ids already had underscores in 1.0.12
(`references/dynamic-content.md`).

## 1.0.13 → 1.0.14

Released 2026-11-24. Read from the Pro package, diffed against 1.0.13, and run on the
live test site the same day.

**`wp plugin update mosaic` can report success and change nothing.** Mosaic's updater
stages the package in `plugins/mosaic-next/` and, when the data version is unchanged,
moves it over `plugins/mosaic/` with `move_dir()`
(`MosaicUpgradeLayer/Update/UpdateInteraction.php`, `filterUpgraderInstallPackageResult`)
- without checking the result. Run by a system user that cannot delete inside
`mosaic/` (on a managed host, the server's master user, where the folders belong to
the application's own user and give the group only `r-x`), that move fails silently:
WP-CLI prints "Updated", `mosaic/` stays the old version, the new one sits inactive in
`mosaic-next/`. The package itself was the real one; licensing and the download were
not the problem. Run the update as the user that owns `wp-content/plugins/mosaic/`
(1.0.13 went in that way), and never trust the CLI line: check `Version:` in
`mosaic/mosaic.php` afterwards. To finish a half-done update by hand, copy
`mosaic-next/` to a new folder as the owning user (dirs 775, files 664), move
`mosaic/` aside and the copy into its place; `wp plugin list` then shows 1.0.14 active.
A leftover `mosaic-next/` owned by the other user has to be removed by that user.

**No data migration.** `defines.php`: `version 1.0.14`, `dataVersion 1.0.12`. Minimums
unchanged (PHP 8.2, WordPress 6.9).

**Re-extracted: nothing changed.** Every extractor re-run against 1.0.14 rewrote its
table byte for byte, and `check_tables.py` passes. The unauthenticated REST index lists
the same 115 routes with the same methods and arguments. Only three PHP files changed:

| file | change |
|---|---|
| `Mosaic/Database/MosaicDB.php` | readers throw on a lost connection - the empty-root fix (`references/facts.md`) |
| `Mosaic/Builder/FrontendRenderer.php` | a `DatabaseException` on a front-end render answers 503, `Retry-After: 30`, no-cache |
| `Mosaic/NodeTypes/Text/TextElementMResource.php` | the text filter uses the tag the element renders with (below) |

The rest is the editor bundles (multi-select, bulk styling, the interaction-preview
fix) and translations; none of it changes what is stored.

**Dynamic text with block HTML** (measured on the live site, post content holding two
paragraphs and a heading): a `text` node whose tag comes from its Paragraph or Heading
variant, with no `tagName`, used to filter its dynamic content as if it had no tag -
block tags allowed - and printed them inside its `<p>` / `<h2>`, which the browser
splits into empty paragraphs. 1.0.14 filters with the rendered tag:

| text node | renders | dynamic `post/content` comes out |
|---|---|---|
| no `tagName`, no variant | `<div>` | the block HTML, intact |
| `tagName: "div"` | `<div>` | the block HTML, intact |
| `tagName: "p"` or `"h2"` | `<p>` / `<h2>` | text only, block tags stripped, runs joined with no space |
| Paragraph / Heading 2 variant, no `tagName` | `<p>` / `<h2>` | the same - this is the case 1.0.14 fixed |

No empty `<p>` on the page. To show post content with its paragraphs, use a `div` text
(or no tag). `VAR` and `VAR_RAW` behaved the same here.

**On the live site:** the same 90 pages answered as before (88 × 200, the front page's
own permalink 301, checkout 302), no page's size moved more than 1.28%, 238 roots and no
duplicates before and after. The WP-CLI JSON export of the live theme was identical
before and after the upgrade apart from its version stamp; `theme_import.php` +
`theme_zip_compare.php` passed 22 of 22. `sync_nodes.py` on a throwaway two-page site:
an unchanged spec gave 0 differences, a one-line edit 1, a structural change rebuilt the
template, and the re-check gave 0.

**Mosaic's own ZIP (`theme_zip.py`) needed two fixes - broken since 1.0.12, not by
1.0.14.** 1.0.12 made the export's download and the import's upload "tick isolated":
the download serves the piece at the byte `offset` the client posts, and each upload
chunk carries `chunkIndex` and `chunkSize`; a chunk's tick never reports completion, the
call with `chunkIndex == totalChunks` does. Without them the export failed with
"Missing arguments [offset]" and the import with "Missing arguments". With the fix a
480-node theme went through export and test-mode import; the copy lacked 11 nodes whose
parent was not in that theme (a second `template-external` per master, left over from
older tools) and one variant, which the export itself left out. A 23,848-node theme
exported fine but its import died in `createTemplates` on PHP's 512M memory limit
(`ValidatorFractionalIndex.php`, deep in heal) and created nothing; the import flow's
PHP is unchanged from 1.0.12, so this is the theme's size, not 1.0.14. For a theme that
large use `theme_export.php` / `theme_import.php`.

Not measured: the 503 (it needs the database to go away); the editor-only features.

## 1.0.14 → 1.0.15

Read from the Pro package (dated 2026-11-30), diffed against 1.0.14, and installed on the
live test site on 2026-12-01.

**No data migration.** `defines.php`: `version 1.0.15`, `dataVersion 1.0.12`. Minimums
unchanged (PHP 8.2, WordPress 6.9). No new table; the static export keeps its settings as
one more row type (`staticExportSettings`) in `mosaic_settings`, written only when they are
saved - an unsaved site exports with the defaults.

**Re-extracted:** ten of the eleven source tables came out byte for byte the same (node
types, properties, placement, default children, style properties and states,
interactions, dynamic variables). `pluggables.csv` gained six rows:

| registry | new ids |
|---|---|
| FormActions | `formspark`, `formspree`, `make` |
| DeployTargets (Pro) | `cloudflare`, `folder`, `zip` |

`extract_pluggables.py` now reads `Mosaic/Plugins/Pro/<Registry>/` as that registry and
skips the deploy milestones a target registers with the same `setID` call.

**REST: 115 → 120 routes** (captured live, admin, from the site's own index; the variant
catalogue, condition subjects and table columns did not change):

| route | methods |
|---|---|
| `/theme/<themeID>/staticExport` | POST - the milestone flow below |
| `/staticExportSettingsEditorInstance` | GET |
| `/staticExportSettingsEditorInstance/check`, `/checkout`, `/commit` | POST - the usual editor-instance trio |

**Static export (Pro).** `Mosaic/StaticExport` renders the site into static files and
hands them to a deploy target: `zip` (the default), `folder` (on the server) or
`cloudflare`. It refuses to start with Plain permalinks, with a non-Mosaic active theme,
or while another run holds the lock. The flow is the theme export's protocol: start with
`{themeID, mode: "build"}`, then drive `staticExportCheckServer`, `staticExportFindPages`,
`staticExportRenderPages`, `staticExportCollectFiles`, `deploy-zip-zip` and `download`
(the same download milestone as the theme ZIP, `offset` included). Measured on the test
site: 90 published pages gave 585 files, 115 of them HTML (posts and archives included),
19.7 MB zipped, in about 2.5 minutes, page rendering 120 s of it. The pages carry no
absolute site URL and no `wp-json`; forms on them get `data-is-static-export="true"` and,
in the browser, messages for a form that cannot be sent from the copy. Nothing was left
in uploads afterwards. The Cloudflare target was not run.

**Folder target** (`deploy-folder-compare`, `deploy-folder-copy`; run on the test site
2026-12-01 with `static_export.py --folder`): same four engine milestones, then a
comparison against `.mosaic-export.php` (the record of what the last export wrote,
behind a PHP exit header) and a copy in 50-file batches. 90 pages: 585 files, 115 HTML,
30 MB on disk, 19.4 MB as .tgz, 2.3 minutes (rendering 125 s); nothing written outside
the folder. The path is read from the run's own copy of the settings in its lock row,
so the saved destination can be put back right after the start. Mosaic refuses only
WordPress's own folders (its root, wp-admin, wp-includes, plugins, themes, wp-content,
uploads): a folder inside the web root is accepted and would be public. The settings
row (`b7c2e4a1-...` in mosaic_settings, `data` `{}` until saved) is written on the
first save. On a production site with 555 MB of uploads the ZIP's `download` step
timed out; the folder target took about 35 minutes (rendering about 25) for 1,627
HTML pages, 2,237 files, 247 MB. A form whose action is a webhook keeps that
action's URL in `data-mosaic-form-config` on every page it appears on.
`tools/static_export.py` drives this flow for a backup: a ZIP, or (since v1.48.0) a
folder on the server that it packs and fetches; it never selects Cloudflare.

**Form changes that reach existing sites:**
- Webhook actions gained "Send all form fields" (`sendAllFields`). It is **on unless
  the setting says `'0'`**, which includes every webhook saved before 1.0.15, so an
  existing webhook now posts every field, not only the mapped ones.
- A non-GET webhook can also be sent from the browser on a static copy.
- The field schema carries `authoredRawName` (the `name` attribute as written, `[]`
  kept); the form name is now escaped on output (it may come from submitted fields).

**Dynamic text:** the templating lexer tested `!empty($string)` and now tests
`!== ''`, so a literal or computed `"0"` is kept instead of dropped.

**Other PHP:** theme export / import milestones return their error text in the reply's
`messages` instead of an admin notification (`theme_zip.py` already reads both);
Mosaic's test mode needs the WordPress theme folder of the previewed theme to exist;
`TurnstileVerifier` moved under the Turnstile element. Nothing changed in the node
writers, the editor commit, templates or WooCommerce.

**On the live site:** installed as the application user with `wp plugin install <zip>
--force` (the files came out 755/644; set back to 775/664 as before). Every table's row
count and checksum, the override health and the roots (239, no duplicates) were the same
before and after; the same 90 pages answered as before (88 × 200, 301, 302), no page's
size moved more than 1.30%. The WP-CLI JSON export was identical apart from its version
stamp and `theme_import.php` + `theme_zip_compare.php` passed 22 of 22 (copy deleted).
Not re-run on 1.0.15: `sync_nodes.py` on a throwaway site (the commit path is unchanged),
the sweeps and the browser passes.

## 1.0.15 → 1.0.16

Offered as an update on the live test site and installed there on 2026-12-10; the
installed tree was diffed against 1.0.15.

**No data migration.** `defines.php`: `version 1.0.16`, `dataVersion 1.0.12`. No table
changed (`SHOW CREATE TABLE` identical for every `wp_mosaic_*` table), and the REST index
still has 120 routes. Twelve PHP files changed; the rest is the editor and admin
bundles, the theme stylesheet and translations.

**Re-extracted:** ten of the eleven source tables are byte for byte the same.
`pluggables.csv` gained one row: DeployTargets (Pro) `bunny`.

**Bunny.net deploy target (Pro static export).** A third destination beside `zip`,
`folder` and `cloudflare`. Settings: `zoneName` (a Storage zone, which must have a Pull
zone linked), `apiKey` (the account API key, a secret field) and an optional `folder`.
Milestones `upload` (zone lookup, listing, SHA-256 comparison, upload, delete) and
`purge` (purges the linked pull zones). Two things to know before pointing it at a zone:
- **Inside the folder it deletes every file the build does not have; with no folder
  that is the whole zone** (Bunny's own `bunnycdn_errors/` and the zone's 404 page
  excepted). Never aim it at a zone that holds anything else.
- A zone has one 404 page, so the site exported last owns it.
The zone's storage credential it looks up is kept in the run's lock row, not in the
state file in the run's working folder.
Not run here. `tools/static_export.py` still exports only to a ZIP or a server folder
and cancels any other saved destination.

**Image elements, measured on the site by calling the new code:**
- A width or height left empty is filled from the file. Before, both came from the
  file as is, so `width 600` on a 1200×800 file gave `600 × 800` (stretched box);
  now the empty side follows the file's ratio: `600 × 400`, and height `400` alone
  gives `600 × 400`. A non-numeric side (`50%`) still takes the file's other value as is.
- The SVG size reader looks at the first 4 KB of the file, not 100 bytes, and reads only
  the root `<svg>` tag: `120px`/`40px` → 120×40 (unitless or px only), `em` falls back to
  the `viewBox` (300×100), `viewBox="0,0,24.5,12.4"` → 25×12, an `<svg>` after 600 bytes
  of comments → found. 1.0.15 returned no size for the px, comma and late cases.
- The theme stylesheet now gives a `.m-image` that has a non-empty, non-zero width and
  height `contain: size` with `contain-intrinsic-size: attr(width px) attr(height px)` in
  browsers that support `attr()` lengths, so a lazy image holds its box before it loads;
  `img { width: initial }` no longer applies to `sizes="auto"` images.

**Other:** the admin menu icon and the hidden first submenu item moved into
`AdminMenuItem` (both the run layer and the upgrade layer); nothing else in the node
writers, the editor commit, forms, templates or WooCommerce changed in PHP.

**On the live site:** `wp plugin update mosaic` as the application user (the files came
out 755/644; set back to 775/664). Database dump and the 1.0.15 folder kept on the
server first. Tables, the row baseline, the override health and the roots (239, no
duplicates) were the same before and after; the same 90 pages answered (88 × 200, 301,
302; `/shop/` is still the WooCommerce coming-soon 406 without a query string), no
page's size moved more than 1.22%. The WP-CLI JSON export was identical apart from its
time and version stamp; `theme_import.php` + `theme_zip_compare.php` passed 22 of 22
(copy deleted). Not re-run on 1.0.16: `sync_nodes.py`, the sweeps and the browser passes.
