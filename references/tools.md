# Tools and the session

Every tool in `tools/`, and where the REST session comes from. Moved out of SKILL.md on 2026-11-16 (skill SOP pass).

## Tools

| tool | does |
|---|---|
| `mo.py` | query the measured surface - **the front door** |
| `benchmark_tokens.py` | reproduce the token figures: source vs tables vs query, six tasks |
| `build_page.py` | commit one page spec through the verified write path |
| `build_site.py` | a whole site: one master with the shell, one document per page. It makes a NEW master and new templates on EVERY run and re-binds every page it builds, so a one-line change means a full rebuild, and building only some pages leaves the site split across masters (a header edit then reaches some pages and not others). For changes to a built site use `sync_nodes.py`. New theme variables go to the collection that takes their type (`collection` / `group` / `modes` in the spec, references/building.md); an existing one stays in its collection and are read back after the commit: a colour that did not arrive stops the build |
| `verify_rwd.py` | does every `_t`/`_m` declaration reach the served stylesheet? |
| `verify_browser.py` | does the **browser** compute what the stylesheet promised - and does the result pass a design audit? The audit includes `ROUND_NOT_ROUND`: every element whose corners are all >= 999px or >= 50% is measured with `getBoundingClientRect` at rest and hovered, and an unequal width and height is an error (a pill longer than 1.5 : 1, or one showing more than 2 characters of text, is not). `--round URL ...` runs that check alone on any public page: no spec, no session, images and fonts not fetched, stops at the first 403 |
| `verify_intro.py` | does the page-load animation play, and - the part that matters - does it END and hand the page back? |
| `verify_menus.py` | build and drive every site-menu option: does hover hold, do the keyboard and a touch tablet work, does the phone drawer trap focus, close on Esc and stay above a sticky header? |
| `verify_loop.py` | a decoration that runs forever: does it loop (paused-timeline scrub), does it bury text or controls anywhere a reader can rest, does it open by pointer and by keyboard, is it still under reduced motion? |
| `probe_accordion.py` | the accordion family nested as its factory requires, plus the guard's refusal of the bare node - the probe that corrected two rows of this skill's own tables |
| `from_elementor.py` | an Elementor `_elementor_data` tree -> a Mosaic page spec, with every element it cannot convert reported by name and reason (`--strict` to refuse a lossy spec) |
| `inline_html.py` | an HTML fragment -> `text` / `list` nodes with `wysiwyg-span` / `-link` / `-linebreak` inside, for content that arrives as HTML (a 1.0.11 text run prints tags literally); `from_elementor.py` uses it |
| `verify_conversion.py` | did the conversion carry the page? every source string, image, link and heading level looked for on the delivered Mosaic page |
| `sweep_node_types.py` | commit every node type one per document and assert the delivered HTML |
| `sweep_style_properties.py` | write every style property and check the compiled CSS |
| `sweep_node_properties.py` | probe every node property with a value from its own validator chain |
| `sweep_style_states.py` | write every style state and check the selector it compiled to |
| `sweep_components.py` | build a component, instance it twice, and prove one definition served both |
| `sweep_interactions.py` | which interaction animation shapes survive to the frontend payload |
| `interactions.py` | a library, not a command: `tween`, `on`, `mode_switch`, `set_cookie`, `cookie_is`, `hide_at_end`, `suspend` / `resume`, `class_target` - every interaction shape in the form the editor stores |
| `verify_recipes.py` | builds Mosaic's four docs tutorials on one page and drives each in Chromium |
| `theme_export.php` / `theme_import.php` | move a whole theme across installs, ids intact |
| `theme_zip.py` | drive Mosaic's OWN export/import - the ZIP the editor makes, attachments included, over the milestone protocol; import lands in test mode unless told `--activate`. Sends the `offset` / `chunkIndex` / `chunkSize` that 1.0.12+ requires (measured on 1.0.14; 1.0.8-1.0.11 do not read them, per their source); a theme of ~20k nodes can exhaust a 512M PHP limit on import - use `theme_export.php` / `theme_import.php` for those |
| `static_export.py` | Mosaic 1.0.15+ (Pro): run the site's static export over REST - no wp-admin, no WP-CLI command exists for it. **ZIP** (`--out`): the archive comes back through the `download` milestone; any other saved destination is cancelled before anything is built. **Folder** (`--folder PATH`): for a site too big for the download (a 555 MB-uploads site timed out with nothing downloaded) - it commits `destination: folder` + the path, starts, and puts the saved settings back right after the start reply (the run keeps its own copy; on a site that never saved the settings this leaves the settings row with the old values, as one save in wp-admin would). The path must be absolute and outside the web root (a `public_html`/`www`/`htdocs`/`httpdocs`/`web`/`wwwroot`/`html` segment, or inside `--webroot`, is refused before any write; Mosaic itself only refuses WordPress's own folders). `--ssh HOST [--ssh-key K]` packs it on the server (`<folder>.tgz` next to it, `.mosaic-export.php` left out) and streams it back over ssh with size + SHA-256 checked (not scp: Cloudways chroots SFTP); `--no-export` redoes only the pack/fetch/check. Every request retried 3x on 502/503/504 or a dropped connection; `--max-minutes` (25 ZIP / 60 folder) cancels instead of waiting; a progress line every `--progress` s. **Checks** the copy (ZIP, .tgz or folder; `--scan` alone checks an existing one): fails on an admin bar or `logged-in` page; warns on every URL a form's static action sends to (`data-mosaic-form-config` `staticActions`, `redirect` excepted), `<form action>` webhooks and webhook-looking hosts elsewhere - `--forms strip` removes those actions, `--forms replace --form-url U` repoints them; default is warn only. Exit 2 when refused (Plain permalinks, non-Mosaic theme, lock held about five minutes after a run, a folder Mosaic won't write) |
| `theme_zip_compare.php` | hold an imported copy against its source, tree for tree - every scoped table, the (parentType, type) shape, which ids survive, and orphans named rather than counted |
| `prune_unbound.php` | delete the templates no post is bound to, the masters no kept template uses, their nodes, then orphan nodes pass after pass - one theme, dry run unless given the bare word `apply` (WP-CLI eats `--apply`), `assign="auto"` templates kept |
| `theme_delete.php` | remove a theme completely through the plugin's own routine; refuses the live one |
| `fix_text_runs.py` | wrap text runs that sit directly under a button, menu-link or other non-text element (built before v1.34.1) in an Inherited text `text` node, so the editor can edit them - every master, template and component, through each document's own commit; dry run unless `--apply`, idempotent, component overrides kept |
| `scan_inline_tags.py` | read only: list every `wysiwyg-text` run whose text holds HTML tags (printed literally on 1.0.11+), with the nearest attrID above it, across every master, template and component - run it before or after a site updates from 1.0.10; also warns on a document with more than one root |
| `fix_inline_tags.py` | rewrite those runs in place as `wysiwyg-span` / `-link` / `-linebreak` nodes (inline_html.py's mapping); a run that is one `<p>`/`<hN>` gives its tag to a text node that has none; lists, tables, images and mixed block/inline runs are skipped and listed; dry run unless `--apply`, idempotent |
| `verify_slider.py` | the slider in a real browser: does it advance, do the arrows and bullets drive it, does the keyboard, does it stop when motion is not wanted - `--label`/`--append` put several sliders in one table, which is where a carousel and a plain slider can be held against each other |
| `verify_navigation.py` | a multi-page site: is every menu item a real `<a href>`, does every page answer 200 (a template that was never bound answers 406 with an empty body, which only a logged-out visitor sees), and with `--viewports` does any page scroll SIDEWAYS - the one question no per-page checker asks - and whether every in-page `#fragment` resolves ON THE PAGE THAT CARRIES IT, which an HTTP check cannot see: a bare `#services` in a SHARED header fetches the current page, answers 200 everywhere, and does nothing on every page but the one that has that section |
| `verify_dialog.py` | the modal in a real browser (1.0.9 and 1.0.10 alike: open is read as `:popover-open` or `dialog.open`): does it open, close, answer Esc, remember, cap - and does an OpenStreetMap carry the coordinates it was given |
| `verify_popovers.py` | 1.0.10's popover in a real browser: opens, lands where its positioning says, blocks nothing, closes the way closedby says, flips, chains, and ends - every check reads `:popover-open`, never an attribute |
| `verify_dialog_lab.py` | the question after "does the modal work": can three nodes be made into a bottom sheet, a side drawer, a corner notice, a full takeover and a gate with no way out - and does each one still fit at phone width, which the page's own width check cannot see |
| `sync_nodes.py` | update a built site IN PLACE: matches the spec to the live master and each page's template by `attrID`, commits only the nodes whose data changed, rebuilds a page's template when its structure changed (one commit, or new tree first and old removed after in batches of 150), refuses a site split across masters or a document with two roots, saves every document's JSON before writing, re-reads and verifies after. Dry run unless `--apply`; `--only shell,about` limits it to the shared master and/or those page slugs (`home` = the front page, whose slug is empty; a page really slugged `home` is selected too); `--attr a,b` limits the comparison and the writes to those subtrees. Before comparing it normalises what Mosaic rewrites on save (re-spaced CSS and colours, rewritten svg, keys a type does not keep, interaction ids, build_page's random list-item uuids) and leaves alone the children heal inserts (references/facts.md, third site). Interaction targets (`settings.target = {"type": "element", "uuid": ...}`) and any other reference to a spec node are rewritten to the live node's id before writing (spec `nodeID` -> attrID -> live id); a target that would name a node not in the document (or, for a template, its master) is refused before the commit and fails the run after it (exit 1). Read the dry run before `--apply`: it should list only what you changed. `build_site.py` makes a new master every run, so use this for any change to a site that is already built |
| `node_write.php` | change the `data` of existing nodes in place from a `{"<node ID>": data}` file - one theme, dry run unless given the bare word `apply`; saves the target rows first (the backup is itself a changes file, to undo), binds every ID with `%s`, and stops on a write that affects anything but exactly one row or leaves more than one more row holding the new value. `selftest` proves on a TEMPORARY table that letter-, digit- and `0`-leading ids each touch only their own row, and that `{}`, a nested `{}` and `[]` are stored unchanged (up to 1.45.0 an object value `{}` was stored as `[]`; with an older copy give values as JSON strings, which are written verbatim). Use it, or copy its rules, for any direct write to `wp_mosaic_*` (references/facts.md, "$wpdb and Mosaic ids") |
| `list_bindings.php` | read only, `wp eval-file tools/list_bindings.php <themeID> > bindings.json`: which template and master serve each post (`wp_mosaic_template_assigns`, which the REST API does not list) - the input `sync_nodes.py` needs |
| `verify_lightbox.py` | the WooCommerce product-image lightbox (PhotoSwipe) at 390 / 820 / 1024 / 1440px: close button flush with the toolbar's top-right corner, counter top-left, spinner out of the flow - WooCommerce's own skin breaks the first at 1024px and below (references/standard-fixes.md) |
| `verify_sticky.py` | a sticky element while the page scrolls: rectangle intersection with every `--avoid` element at each step, never past its `--bound` container, actually stuck at `--top` - a computed `position: sticky` passes a column that rides over the whole page |
| `verify_tokens.py` | the design tokens as the BROWSER resolved them: every `:root` property declared once (a changed value does not retire the old one), non-empty, and actually pointed at by something - a wrong `skinsData` shape still emits the declaration and serves white |
| `verify_components.py` | presses the interactive components on a page and asserts the RESULT - a pane actually swapped, an accordion item actually opened, the map carries the coordinates it was given - because "these all work" is worth what the last press proved |
| `audit_mobile.py` | the RWD defects a sideways-scroll check cannot see - type under the legible floor, controls too small to hit (below `--min-target`, 40px by default), a grid that never collapsed, content escaping a box that is not clipping it - re-opened at every `--widths` |
| `list_fields.php` | every `@VAR` / `@LOOP` name Mosaic registers for one post - custom fields, their derived `__label` / `__url` / `__id` properties, the row variables of each loop - with the value each resolves to (`wp eval-file`) |
| `data_upgrade.py` | after a plugin update, run Mosaic's data migration over its own milestone route - the step wp-admin does from a screen - and set the config's version when the editor API is back |
| `copy_styles.py` | push one node's style onto others, by attrID or prefix |
| `bootstrap_probe_theme.php` | a licence-free scratch theme |
| `mint_session.php` | a matching cookie + `wp_rest` nonce from WP-CLI; `wp eval-file tools/mint_session.php - 20` sets the lifetime in hours (12 by default; the nonce itself lapses within a day). A run that hits an expired session now says SESSION EXPIRED |
| `mosaic_config.py` | the one place a tool resolves the site URL and session - environment (`MOSAIC_SITE_URL` / `MOSAIC_REST_COOKIE` / `MOSAIC_REST_NONCE`) over `--config` file, so a credential never has to be written to disk |
| `override_health.sql` | read only, `wp db query < tools/override_health.sql`: component instances whose override nodes heal emptied into `{"override":{"originalID":…}}` shells, and duplicate override nodes. Run it before and after deleting a root or changing a component (references/facts.md) |
| `email_template_check.php` | read only, `wp eval-file tools/email_template_check.php`: on a Mosaic site with WooCommerce, whether each block-email template (`email-general`, `wooemailtemplate`, every `woo_email` one) resolves to Mosaic's "Mosaic is running!" placeholder. Sends no mail; exits 1 only when block emails are on and one is replaced (references/facts.md) |
| `check_tables.py` | re-extract all eleven source-derived tables and diff them against the shipped ones - the check for a table that is not wrong but STALE, which nothing else can see |

## The session, and where it comes from

Every tool that writes needs a site URL, a logged-in cookie and a matching
`wp_rest` nonce. **Never go looking for them on the user's machine** - not in a
browser profile, not in `wp-config.php`, not in a dotfile. Ask, or have the user
mint them:

```bash
wp eval-file tools/mint_session.php        # on the server, prints COOKIE= and NONCE=
```

Then either export them, which keeps the credential off disk entirely:

```bash
export MOSAIC_SITE_URL=https://example.com
export MOSAIC_REST_COOKIE='wordpress_logged_in_…=…'
export MOSAIC_REST_NONCE=0a0326da96
python tools/build_site.py --site sites/moksa.json
```

or pass a JSON file the user wrote:

```bash
python tools/build_site.py --config sweep.json --site sites/moksa.json
```

`tools/mosaic_config.py` is the single place that resolves this, and the
environment wins over the file. Installed as a plugin, the three values are
`userConfig` options - the cookie and the nonce `sensitive: true`, so Claude Code
masks them and stores them in the platform credential store rather than in
`settings.json`.
