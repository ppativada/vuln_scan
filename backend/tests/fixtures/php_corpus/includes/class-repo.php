<?php
namespace Acme\Db;

use Acme\Lib\Logger as Log;

trait LoggerTrait {
    protected function log($msg) {
        error_log($msg);
    }
}

abstract class BaseRepo {
    public function __construct() {
        $this->connect();
    }

    protected function connect() {
        return strtolower('x');
    }
}

class Repo extends BaseRepo implements \JsonSerializable {
    use LoggerTrait;

    public static function find(int $id) {
        $r = new static();
        return $r->load($id);
    }

    public function load($id) {
        $this->log("load $id");
        acme_format($id);
        return self::table() . $id;
    }

    public function save($item) {
        $logger = new Log();
        $logger->info('save');
        parent::connect();
        unserialize($item);
    }

    public static function table() {
        return 'acme';
    }

    public static function filter_content($c) {
        return $c;
    }

    public static function rest_create($req) {
        return new self();
    }

    public function remove($id) {
    }

    public function render() {
    }

    public function jsonSerialize(): mixed {
        return [];
    }
}
