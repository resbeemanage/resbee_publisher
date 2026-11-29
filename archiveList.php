<?php
// Archive list for the journal pages. Reads data/archive.json, written by the Publish admin.
// Replaces the old version, which built SQL from request data (SQL injection).
header('Content-Type: text/html; charset=utf-8');
header('X-Content-Type-Options: nosniff');

$file = __DIR__ . '/data/archive.json';
$data = is_readable($file) ? json_decode(file_get_contents($file), true) : [];
if (!is_array($data)) { $data = []; }

$type = isset($_POST['pagtyp']) ? $_POST['pagtyp'] : '';

if ($type === 'archive') {
    $j = isset($_POST['journal']) ? (string)$_POST['journal'] : '';
    if (!preg_match('/^[0-9]{1,3}$/', $j) || !isset($data[$j])) { echo '[]'; exit; }
    $out = [];
    foreach ($data[$j] as $issue) { $out[] = ['id' => $issue['id'], 'title' => $issue['title']]; }
    echo json_encode($out, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
}

if ($type === 'article') {
    $j = isset($_POST['journal_id']) ? (string)$_POST['journal_id'] : '';
    $i = isset($_POST['issue_id']) ? (string)$_POST['issue_id'] : '';
    if (!preg_match('/^[0-9]{1,3}$/', $j) || !preg_match('/^(v[0-9]{1,3}i[0-9]{1,3}|[0-9]{1,6})$/', $i) || !isset($data[$j])) { echo '[]'; exit; }
    foreach ($data[$j] as $issue) {
        if ($issue['id'] === $i) {
            echo json_encode($issue['articles'], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
            exit;
        }
    }
    echo '[]';
    exit;
}

http_response_code(400);
echo '[]';
