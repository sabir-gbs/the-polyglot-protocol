<?php

declare(strict_types=1);

require __DIR__ . '/../src/Tally.php';

$stream = fopen('php://memory', 'r+');
fwrite($stream, "pen,2\nink,1\npen,3\n");
rewind($stream);
$actual = Tally::report($stream);
if ($actual !== "ink,1\npen,5\n") {
    throw new RuntimeException(var_export($actual, true));
}
