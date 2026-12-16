<?php
namespace App\Http\Controllers;

use Illuminate\Routing\Controller;

class UserController extends Controller {
    public function show($id) {
        return $id;
    }

    public function store() {
        return request()->all();
    }
}
