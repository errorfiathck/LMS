<?php
/** Install in public_html. Token must be configured outside public_html. PHP 8.1+. */
declare(strict_types=1);
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: private, no-store');
header('X-Content-Type-Options: nosniff');
function fail(int $status): never { http_response_code($status); echo '{"error":"Directory unavailable"}'; exit; }
// A file outside the web root avoids exposing credentials in the public inventory.
$secretFile = dirname(__DIR__) . '/.academy-index-token';
$token = is_readable($secretFile) ? trim((string)file_get_contents($secretFile)) : '';
$authorization = $_SERVER['HTTP_AUTHORIZATION'] ?? $_SERVER['REDIRECT_HTTP_AUTHORIZATION'] ?? '';
if (strlen($token) < 32 || !hash_equals('Bearer ' . $token, $authorization)) fail(403);
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET') fail(405);
$path = $_GET['path'] ?? '';
if (!is_string($path) || strlen($path) > 2048 || str_contains($path, '\\') || preg_match('/[\x00-\x1f\x7f]/', $path)) fail(400);
if ($path !== '' && (str_starts_with($path, '/') || !str_ends_with($path, '/'))) fail(400);
$parts = $path === '' ? [] : explode('/', rtrim($path, '/'));
$root = realpath(__DIR__);
$directory = $root;
foreach ($parts as $part) {
    if ($part === '' || str_starts_with($part, '.')) fail(400);
    $directory .= '/' . $part;
    if (is_link($directory)) fail(403);
}
$resolved = realpath($directory);
if ($resolved === false || ($resolved !== $root && !str_starts_with($resolved, $root . '/')) || !is_dir($resolved) || !is_readable($resolved)) fail(404);
$entries = [];
$extensions = ['mp4','webm','mp3','wav','ogg','m4a','aac','png','jpg','jpeg','webp','gif','pdf','docx','pptx','xlsx','txt','zip','csv','json','md','7z','rar'];
try {
    foreach (new DirectoryIterator($resolved) as $file) {
        $name = $file->getFilename();
        if (str_starts_with($name, '.') || $file->isLink() || !$file->isReadable()) continue;
        $folder = $file->isDir();
        if (!$folder && (!$file->isFile() || !in_array(strtolower(pathinfo($name, PATHINFO_EXTENSION)), $extensions, true))) continue;
        $entries[] = ['name' => $name, 'is_folder' => $folder];
    }
} catch (UnexpectedValueException $error) { fail(404); }
$result = json_encode(['path' => $path, 'entries' => $entries], JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE);
if ($result === false || strlen($result) > 2000000) fail(413);
echo $result;
