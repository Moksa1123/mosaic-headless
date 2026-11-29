<?php
/**
 * Are WooCommerce's block-email templates being replaced by Mosaic's placeholder?
 * Read only: no mail is sent, nothing is written.
 *
 *   wp eval-file tools/email_template_check.php
 *
 * Mosaic's MosaicCurrentTheme hooks get_block_file_template and answers EVERY
 * "<mosaic theme>//<slug>" it has no template for with themes/mosaic/templates/running.html
 * ("Mosaic is running!"). WooCommerce's block email editor looks its frame templates up
 * the same way (get_stylesheet() . '//email-general', '//wooemailtemplate'), so on a
 * Mosaic site every block email goes out as that one heading, and nothing reports an
 * error (references/facts.md, "WooCommerce block emails become 'Mosaic is running!'").
 *
 * The check asks get_block_template() for each email template exactly as WooCommerce
 * does, so a site that already carries a fix, or has the template saved in the editor,
 * reads OK. Templates checked: every registered template whose post_types include
 * woo_email, plus email-general and wooemailtemplate by name.
 *
 * Lines: OK / REPLACED per template, then a verdict. Exit code 1 only when block emails
 * are ON and at least one template is replaced; with the editor off the replaced lines
 * are a warning of what turning it on would do.
 */
if (!function_exists('get_block_template')) {
    WP_CLI::error('WordPress 5.9+ is required');
}
$stylesheet = get_stylesheet();
$isMosaic = strpos($stylesheet, 'mosaic-') === 0;
$wooActive = class_exists('WooCommerce');
$blockEmail = get_option('woocommerce_feature_block_email_editor_enabled', 'no') === 'yes';
WP_CLI::log("theme: $stylesheet" . ($isMosaic ? ' (Mosaic)' : ' (not a Mosaic theme)'));
WP_CLI::log('WooCommerce: ' . ($wooActive ? 'active' : 'not active') . '; block email editor: ' . ($blockEmail ? 'ON' : 'off'));

$placeholder = defined('MOSAIC_PATH') && is_readable(MOSAIC_PATH . 'themes/mosaic/templates/running.html')
    ? trim((string) file_get_contents(MOSAIC_PATH . 'themes/mosaic/templates/running.html')) : '';

$slugs = ['email-general' => true, 'wooemailtemplate' => true];
if (class_exists('WP_Block_Templates_Registry')) {
    foreach (WP_Block_Templates_Registry::get_instance()->get_all_registered() as $t) {
        if (in_array('woo_email', (array) $t->post_types, true)) {
            $slugs[$t->slug] = true;
        }
    }
}

$replaced = 0;
foreach (array_keys($slugs) as $slug) {
    $t = get_block_template($stylesheet . '//' . $slug, 'wp_template');
    $content = $t ? trim((string) $t->content) : '';
    $isPlaceholder = $content !== '' && (strpos($content, 'Mosaic is running') !== false
        || ($placeholder !== '' && $content === $placeholder));
    if ($isPlaceholder) {
        $replaced++;
    }
    WP_CLI::log(sprintf('  %-9s %-22s source=%s', $isPlaceholder ? 'REPLACED' : ($t ? 'OK' : 'MISSING'), $slug,
        $t ? $t->source : '-'));
}

if ($replaced === 0) {
    WP_CLI::success('no email template is replaced by the Mosaic placeholder');
    return;
}
$msg = "$replaced email template(s) resolve to Mosaic's running.html - block emails would be sent as 'Mosaic is running!'";
if ($blockEmail && $wooActive) {
    WP_CLI::error($msg . '. Fix: references/facts.md');
}
WP_CLI::warning($msg . ' once the block email editor is turned on. Fix before turning it on: references/facts.md');
