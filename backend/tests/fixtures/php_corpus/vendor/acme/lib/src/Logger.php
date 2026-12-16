<?php
namespace Acme\Lib;

class Logger {
    public function info(string $m): void {
        echo $m;
    }
}
