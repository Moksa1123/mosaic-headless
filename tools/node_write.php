<?php
/**
 * Change the `data` of existing Mosaic nodes in place, one row at a time, safely.
 *
 *   wp eval-file tools/node_write.php <themeID> <changes.json>            # dry run
 *   wp eval-file tools/node_write.php <themeID> <changes.json> apply      # write
 *   wp eval-file tools/node_write.php selftest                            # regression test
 *
 * changes.json is {"<node ID>": <new data object>, ...}. Before writing, every target
 * row's current data is saved next to changes.json as node-write-backup-<time>.json in
 * the same format, so the backup is itself a changes file: feed it back to undo.
 * Arguments are positional (WP-CLI takes any --flag as its own).
 *
 * Why this exists (demo site, 2026-11-29): a one-off script called
 *   $wpdb->update('wp_mosaic_nodes', ['data' => $json], ['ID' => $id, 'themeID' => $t]);
 * without a format array. $wpdb->field_types hardcodes 'ID' => '%d' for WordPress core
 * tables, so the uuid was cast to an integer: intval('3e98288b-...') is 3, and any
 * id starting with a letter is 0. MySQL then compares the varchar ID with that number
 * after converting each ID to a number, so `WHERE ID = 0` matched every node whose id
 * starts with a letter and `WHERE ID = 9` every id like '0009afb6-...'. 318 intended
 * writes overwrote about 15,800 rows of one theme (masters, components, ~210 templates)
 * with the same few values - and wpdb reported success. theme_import.php had already
 * met the same cast on insert.
 *
 * The rules this tool enforces, and any other writer to wp_mosaic_* should copy:
 *   - bind every ID with %s in a prepared statement; never $wpdb->update/insert/delete
 *     without an explicit all-%s format array;
 *   - match with BINARY ID = %s AND themeID = %s, and require exactly one affected row;
 *     stop (exit 1) on anything else;
 *   - after each write, the number of rows holding the new value must have gone up by
 *     exactly one (it catches a WHERE that matched more than it should, even when
 *     the affected count looks right);
 *   - save the target rows before the first write, and print where;
 *   - decode changes.json as objects: an empty object {} must be written as {}, never [].
 *     Up to 1.45.0 this tool decoded with assoc=true, so {} (a template root, or any
 *     nested empty object such as "states":{"&":{}}) came back from wp_json_encode as
 *     [] - and the dry run could not show it, because it compared through the same
 *     lossy round trip. A value given as a JSON string is written verbatim, then and now.
 * `selftest` also checks that {}, a nested {}, [] and a string value come out unchanged.
 * `selftest` builds a TEMPORARY copy of wp_mosaic_nodes (gone when the process ends),
 * writes to a letter-leading, a digit-leading ('0009afb6'), an exponent-looking
 * ('9e1b...') and a '0'-leading id, and checks that only that one row changed each time.
 */

global $wpdb;
$args = isset($args) ? $args : [];

/**
 * Write one node's data. Returns null on success, an error string otherwise.
 * $table is the full table name (the selftest passes its temporary copy).
 */
function mosaic_node_write_one($table, $theme, $id, $newData) {
    global $wpdb;
    $old = $wpdb->get_var($wpdb->prepare("SELECT data FROM `$table` WHERE BINARY ID = %s AND themeID = %s", $id, $theme));
    if ($old === null) return "$id: no such node in theme $theme";
    if ($old === $newData) return null;
    $holders = function () use ($wpdb, $table, $theme, $newData) {
        return (int) $wpdb->get_var($wpdb->prepare("SELECT COUNT(*) FROM `$table` WHERE themeID = %s AND BINARY data = BINARY %s", $theme, $newData));
    };
    $before = $holders();
    $n = $wpdb->query($wpdb->prepare("UPDATE `$table` SET data = %s WHERE BINARY ID = %s AND themeID = %s", $newData, $id, $theme));
    if ($n !== 1) return "$id: UPDATE affected " . var_export($n, true) . " rows, expected 1 ({$wpdb->last_error})";
    $after = $holders();
    if ($after !== $before + 1) return "$id: rows holding the new value went $before -> $after, expected +1";
    return null;
}

function mosaic_node_write_encode($v) {
    $s = is_string($v) ? $v : wp_json_encode($v);
    if ($s === false || json_decode($s) === null) WP_CLI::error('a new value is not valid JSON');
    return $s;
}

/**
 * changes.json text -> [node ID => the exact string to store]. Decoded as objects, not
 * arrays: with assoc=true an empty object {} comes back as array() and wp_json_encode
 * writes it as [] (up to 1.45.0 - see the header). A string value is kept verbatim.
 */
function mosaic_node_write_parse($text) {
    $changes = json_decode($text);
    if (!is_object($changes) || !get_object_vars($changes)) WP_CLI::error('changes.json must be a non-empty {"<node ID>": data} object');
    $out = [];
    foreach (get_object_vars($changes) as $id => $data) $out[(string) $id] = mosaic_node_write_encode($data);
    return $out;
}

if (($args[0] ?? '') === 'selftest') {
    $src = $wpdb->prefix . 'mosaic_nodes';
    $tmp = $wpdb->prefix . 'mosaic_nodes_nwtest';
    $wpdb->query("DROP TEMPORARY TABLE IF EXISTS `$tmp`");
    if ($wpdb->query("CREATE TEMPORARY TABLE `$tmp` LIKE `$src`") === false) WP_CLI::error('cannot create the temporary table');
    $theme = '00000000-0000-4000-8000-000000000000';
    $ids = ['ab12cd34-0000-4000-8000-000000000001', 'cd56ef78-0000-4000-8000-000000000002',
            '0009afb6-0000-4000-8000-000000000003', '9afb0000-0000-4000-8000-000000000004',
            '9e1b2c3d-0000-4000-8000-000000000005', '0abcdef0-0000-4000-8000-000000000006',
            '00000009-0000-4000-8000-000000000007'];
    foreach ($ids as $i => $id) {
        $wpdb->query($wpdb->prepare("INSERT INTO `$tmp` (themeID, ID, type, data) VALUES (%s, %s, 'text', %s)", $theme, $id, '{"text":"row ' . $i . '"}'));
    }
    $fail = 0;
    foreach ($ids as $i => $id) {
        $snap = $wpdb->get_results("SELECT ID, data FROM `$tmp` ORDER BY ID", OBJECT_K);
        $new = '{"text":"changed ' . $i . '"}';
        $err = mosaic_node_write_one($tmp, $theme, $id, $new);
        $now = $wpdb->get_results("SELECT ID, data FROM `$tmp` ORDER BY ID", OBJECT_K);
        $changed = array_keys(array_filter($now, function ($r) use ($snap) { return $snap[$r->ID]->data !== $r->data; }));
        $ok = $err === null && $changed === [$id];
        $fail += $ok ? 0 : 1;
        echo ($ok ? 'PASS ' : 'FAIL ') . $id . ' changed=[' . implode(',', $changed) . ']' . ($err ? " err=$err" : '') . "\n";
    }
    // empty objects and arrays must survive the changes.json round trip unchanged
    $shapes = [
        'empty object' => '{}',
        'nested empty object' => '{"style":{"states":{"&":{}}},"text":"a"}',
        'empty array' => '{"interactions":[]}',
        'top-level empty array' => '[]',
    ];
    $file = [];
    $k = 0;
    foreach ($shapes as $label => $json) $file[$ids[$k++]] = json_decode($json);
    $file[$ids[$k]] = '{"keep":{},"as":"string"}';   // a string value is written verbatim
    $parsed = mosaic_node_write_parse(wp_json_encode($file));
    $expect = array_values($shapes);
    $expect[] = '{"keep":{},"as":"string"}';
    $k = 0;
    foreach (array_merge(array_keys($shapes), ['string value']) as $label) {
        $id = $ids[$k];
        $err = mosaic_node_write_one($tmp, $theme, $id, $parsed[$id]);
        $stored = $wpdb->get_var($wpdb->prepare("SELECT data FROM `$tmp` WHERE BINARY ID = %s", $id));
        $ok = $err === null && $stored === $expect[$k];
        $fail += $ok ? 0 : 1;
        echo ($ok ? 'PASS ' : 'FAIL ') . "$label: stored $stored" . ($err ? " err=$err" : '') . "\n";
        $k++;
    }
    // the unsafe call, for the record: show what $wpdb->update does with the same id
    $n = $wpdb->update($tmp, ['data' => '{"text":"unsafe"}'], ['ID' => $ids[0], 'themeID' => $theme]);
    echo "for comparison, \$wpdb->update without formats on {$ids[0]} affected $n rows (" . (strpos($wpdb->last_query, 'ID` = 0') !== false ? 'WHERE ID = 0' : $wpdb->last_query) . ")\n";
    $wpdb->query("DROP TEMPORARY TABLE IF EXISTS `$tmp`");
    if ($fail) { WP_CLI::error("$fail selftest case(s) failed"); }
    WP_CLI::success('every write changed only its own row');
    return;
}

$theme = trim($args[0] ?? '');
$file = $args[1] ?? '';
$apply = ($args[2] ?? '') === 'apply';
if (!preg_match('/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i', $theme) || !is_file($file)) {
    WP_CLI::error('usage: wp eval-file node_write.php <themeID> <changes.json> [apply] | selftest');
}
$changes = mosaic_node_write_parse(file_get_contents($file));
$table = $wpdb->prefix . 'mosaic_nodes';

$backup = [];
$todo = [];
foreach ($changes as $id => $new) {
    $rows = $wpdb->get_col($wpdb->prepare("SELECT data FROM `$table` WHERE BINARY ID = %s AND themeID = %s", $id, $theme));
    if (count($rows) !== 1) WP_CLI::error("$id: " . count($rows) . " rows in theme $theme, expected 1");
    if ($rows[0] === $new) continue;
    $backup[$id] = $rows[0];   // the stored string itself, so an undo writes it back byte for byte
    $todo[$id] = $new;
}
echo count($changes) . " node(s) given, " . count($todo) . " differ from the site\n";
if (!$apply || !$todo) { echo $apply ? "nothing to write\n" : "dry run - add the bare word apply to write\n"; return; }

$bpath = dirname(realpath($file)) . '/node-write-backup-' . gmdate('Ymd-His') . '.json';
if (file_put_contents($bpath, wp_json_encode($backup)) === false) WP_CLI::error("cannot write the backup $bpath - nothing written");
echo "backup of the target rows: $bpath (feed it back as changes.json to undo)\n";
$done = 0;
foreach ($todo as $id => $new) {
    $err = mosaic_node_write_one($table, $theme, $id, $new);
    if ($err !== null) WP_CLI::error("stopped after $done write(s): $err");
    $done++;
}
WP_CLI::success("$done node(s) written, each to exactly one row");
