<?php
// Builds data/archive.json by running the OLD archiveList.php (copied to this folder) against the new database.
// Run from a scratch folder that holds archiveList.php and dbcon.php. Usage: php mk-archive.php OUT.json
error_reporting(E_ERROR);
$out = [];
$dbIssues = 0;
foreach ([1, 2, 3] as $j) {
    $_POST = ['pagtyp' => 'archive', 'journal' => (string)$j];
    ob_start(); include __DIR__ . '/archiveList.php'; $raw = ob_get_clean();
    $issues = json_decode($raw, true);
    if (!is_array($issues)) { fwrite(STDERR, "journal $j: bad output\n"); continue; }
    $list = [];
    foreach ($issues as $is) {
        $id = (string)$is['id'];
        $_POST = ['pagtyp' => 'article', 'journal_id' => (string)$j, 'issue_id' => $id];
        ob_start(); include __DIR__ . '/archiveList.php'; $araw = ob_get_clean();
        $arts = json_decode($araw, true);
        if (!is_array($arts)) { $arts = []; }
        $clean = [];
        foreach ($arts as $a) {
            if (!is_array($a) || !isset($a['title'])) continue;
            $clean[] = ['title' => (string)$a['title'], 'author' => (string)($a['author'] ?? ''), 'path' => (string)($a['path'] ?? '')];
            if (strpos((string)($a['path'] ?? ''), 'article.php') === 0) $dbIssues++;
        }
        $list[] = ['id' => $id, 'title' => (string)$is['title'], 'articles' => $clean];
        printf("journal %d issue %-6s %-40s articles=%d\n", $j, $id, substr($is['title'], 0, 40), count($clean));
    }
    $out[(string)$j] = $list;
}
file_put_contents($argv[1], json_encode($out, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRETTY_PRINT));
echo "articles served by article.php (DB-driven): $dbIssues\n";
