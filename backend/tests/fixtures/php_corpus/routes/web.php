<?php
use Illuminate\Support\Facades\Route;
use App\Http\Controllers\UserController;

Route::get('/users/{id}', [UserController::class, 'show']);
Route::post('/users', 'App\Http\Controllers\UserController@store');
Route::match(['GET', 'POST'], '/hook', function () {
    return 'ok';
});
Route::resource('photos', PhotoController::class);
