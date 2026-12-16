<?php
if (!function_exists('acme_format')) {
    function acme_format($rows) {
        return acme_format_one($rows);
    }
}

function acme_format_one($row) {
    return htmlspecialchars((string) $row);
}
