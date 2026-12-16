<?php
/**
 * Plugin Name: Acme Corpus Plugin
 * Version: 2.1.0
 * Requires PHP: 7.4
 */

require_once __DIR__ . '/includes/helpers.php';
require_once dirname(__FILE__) . '/includes/class-repo.php';
include plugin_dir_path(__FILE__) . 'includes/class-loader.php';
require_once ABSPATH . 'wp-admin/includes/file.php';
include $template;

add_action('wp_ajax_acme_save', 'acme_ajax_save');
add_action('wp_ajax_nopriv_acme_lookup', 'acme_ajax_lookup', 20);
add_filter('the_content', array('Acme\\Db\\Repo', 'filter_content'));
add_shortcode('acme_box', function ($atts) {
    return '<div>' . $atts['title'] . '</div>';
});
register_activation_hook(__FILE__, 'acme_activate');

add_action('rest_api_init', function () {
    register_rest_route('acme/v1', '/items/(?P<id>\d+)', array(
        'methods' => 'GET',
        'callback' => 'acme_rest_get_item',
        'permission_callback' => '__return_true',
    ));
    register_rest_route('acme/v1', '/items', array(
        array(
            'methods' => WP_REST_Server::CREATABLE,
            'callback' => array('Acme\\Db\\Repo', 'rest_create'),
            'permission_callback' => 'acme_can_edit',
        ),
        array(
            'methods' => 'DELETE',
            'callback' => 'acme_rest_delete',
        ),
    ));
});

add_action('admin_menu', 'acme_menu');
function acme_menu() {
    add_menu_page('Acme', 'Acme', 'manage_options', 'acme', 'acme_render_admin');
}

function acme_render_admin() {
    echo esc_html(get_option('acme_title'));
}

function acme_ajax_save() {
    check_ajax_referer('acme');
    $repo = new \Acme\Db\Repo();
    $repo->save($_POST['item']);
    wp_send_json_success();
}

function acme_ajax_lookup() {
    global $wpdb;
    $id = $_GET['id'];
    $rows = $wpdb->get_results("SELECT * FROM t WHERE id = $id");
    acme_format($rows);
    $fn = 'acme_format';
    $fn($rows);
    $items = array_map('acme_format_one', $rows);
    return $items;
}

function acme_rest_get_item($request) {
    return \Acme\Db\Repo::find((int) $request['id']);
}

function acme_rest_delete($request) {
    $obj = get_thing();
    $obj->remove($request['id']);
    $obj->render();
}

function acme_can_edit() {
    return current_user_can('edit_posts');
}

function acme_activate() {
    file_put_contents(__DIR__ . '/ARGUS_EXECUTED', 'this must never run');
}

$loader = new Acme_Loader();
$loader->add_action('init', $loader, 'boot');
