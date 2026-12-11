<?php
/**
 * Player com streaming robusto via PHP
 * Suporte correto a Range requests para vídeos MP4.
 * Configurado para /Volumes/Backup01/velveton/organized
 */

$organizedRoot = '/Volumes/Backup01/velveton/organized';
$videoExt = ['mp4', 'webm', 'mkv', 'avi', 'mov'];

if (isset($_GET['file'])) {
    $rel = str_replace(['../', '..\\', '..'], '', rawurldecode($_GET['file']));
    $file = $organizedRoot . '/' . $rel;

    if (!is_file($file) || !is_readable($file)) {
        http_response_code(404);
        exit('Arquivo não encontrado');
    }

    $size = filesize($file);
    $ext = strtolower(pathinfo($file, PATHINFO_EXTENSION));
    $mime = [
        'mp4'  => 'video/mp4',
        'webm' => 'video/webm',
        'mkv'  => 'video/x-matroska',
        'avi'  => 'video/x-msvideo',
        'mov'  => 'video/quicktime',
    ][$ext] ?? 'video/mp4';

    $start = 0;
    $end = $size - 1;
    $length = $size;

    header('Content-Type: ' . $mime);
    header('Accept-Ranges: bytes');
    header('Cache-Control: public, max-age=86400');

    if (isset($_SERVER['HTTP_RANGE'])) {
        if (preg_match('/bytes=(\d*)-(\d*)/', $_SERVER['HTTP_RANGE'], $m)) {
            $start = $m[1] === '' ? 0 : intval($m[1]);
            $end = $m[2] === '' ? $size - 1 : intval($m[2]);
            if ($start > $end || $start >= $size) {
                header('HTTP/1.1 416 Range Not Satisfiable');
                header("Content-Range: bytes */$size");
                exit;
            }
            $length = $end - $start + 1;
            header('HTTP/1.1 206 Partial Content');
            header("Content-Range: bytes $start-$end/$size");
        }
    } else {
        header('HTTP/1.1 200 OK');
    }

    header('Content-Length: ' . $length);

    $fp = fopen($file, 'rb');
    fseek($fp, $start);

    $buffer = 8192;
    $sent = 0;
    while (!feof($fp) && $sent < $length) {
        $read = min($buffer, $length - $sent);
        echo fread($fp, $read);
        $sent += $read;
        if (connection_aborted()) break;
        flush();
    }
    fclose($fp);
    exit;
}

function listVideos(string $dir): array {
    global $videoExt;
    $videos = [];
    if (!is_dir($dir)) return $videos;

    $iterator = new RecursiveIteratorIterator(
        new RecursiveDirectoryIterator($dir, RecursiveDirectoryIterator::SKIP_DOTS)
    );

    foreach ($iterator as $file) {
        if ($file->isFile()) {
            $ext = strtolower($file->getExtension());
            if (in_array($ext, $videoExt)) {
                $rel = str_replace($dir . '/', '', $file->getPathname());
                $videos[] = [
                    'rel'      => $rel,
                    'name'     => $file->getFilename(),
                    'size'     => $file->getSize(),
                    'quality'  => explode('/', $rel)[0] ?? 'Unknown',
                    'category' => explode('/', $rel)[1] ?? 'Sem categoria',
                ];
            }
        }
    }
    usort($videos, fn($a, $b) => strcmp($a['rel'], $b['rel']));
    return $videos;
}

$videos = listVideos($organizedRoot);
$current = $_GET['v'] ?? '';
$currentVideo = null;
foreach ($videos as $v) {
    if ($v['rel'] === $current) {
        $currentVideo = $v;
        break;
    }
}
?>
<!DOCTYPE html>
<html lang="pt-BR">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Player - Vídeos Organizados</title>
    <style>
        body { font-family: system-ui, sans-serif; background: #111; color: #eee; margin: 0; padding: 20px; }
        .container { max-width: 1200px; margin: 0 auto; }
        video { width: 100%; max-height: 70vh; background: #000; border-radius: 8px; }
        .list { margin-top: 20px; }
        .item { display: flex; justify-content: space-between; padding: 8px 12px; border-bottom: 1px solid #333; }
        .item a { color: #6cf; text-decoration: none; }
        .item a:hover { text-decoration: underline; }
        .badge { background: #333; padding: 2px 8px; border-radius: 4px; font-size: 0.8em; }
        .quality-4K { background: #e74c3c; }
        .quality-FullHD { background: #3498db; }
        .quality-HD { background: #2ecc71; }
        .quality-SD { background: #95a5a6; }
        .quality-INVALID { background: #7f8c8d; }
        h1 { margin-top: 0; }
    </style>
</head>
<body>
<div class="container">
    <h1>Player de Vídeos</h1>

    <?php if ($currentVideo): ?>
        <h2><?= htmlspecialchars($currentVideo['name']) ?></h2>
        <p>
            <span class="badge quality-<?= htmlspecialchars($currentVideo['quality']) ?>"><?= htmlspecialchars($currentVideo['quality']) ?></span>
            <span class="badge"><?= htmlspecialchars($currentVideo['category']) ?></span>
            <span class="badge"><?= number_format($currentVideo['size'] / 1024 / 1024, 1) ?> MB</span>
        </p>
        <video controls autoplay preload="metadata">
            <source src="?file=<?= rawurlencode($currentVideo['rel']) ?>" type="video/mp4">
            Seu navegador não suporta o elemento de vídeo.
        </video>
        <p><a href="?">← Voltar para a lista</a></p>
    <?php else: ?>
        <p>Total de vídeos: <strong><?= count($videos) ?></strong></p>
        <div class="list">
            <?php if (empty($videos)): ?>
                <p>Nenhum vídeo encontrado em <code><?= htmlspecialchars($organizedRoot) ?></code>.</p>
            <?php else: ?>
                <?php foreach ($videos as $v): ?>
                    <div class="item">
                        <div>
                            <a href="?v=<?= urlencode($v['rel']) ?>"><?= htmlspecialchars($v['name']) ?></a>
                        </div>
                        <div>
                            <span class="badge quality-<?= htmlspecialchars($v['quality']) ?>"><?= htmlspecialchars($v['quality']) ?></span>
                            <span class="badge"><?= htmlspecialchars($v['category']) ?></span>
                        </div>
                    </div>
                <?php endforeach; ?>
            <?php endif; ?>
        </div>
    <?php endif; ?>
</div>
</body>
</html>
