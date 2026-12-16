<?php
class Acme_Loader {
    public function add_action($hook, $component, $callback) {
        add_action($hook, array($component, $callback));
    }

    public function boot() {
        $this->render();
    }

    public function render() {
        echo 'loader';
    }
}
