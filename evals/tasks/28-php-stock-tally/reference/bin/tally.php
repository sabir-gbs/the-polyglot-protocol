<?php

declare(strict_types=1);

require __DIR__ . '/../src/Tally.php';

try {
    fwrite(STDOUT, Tally::report(STDIN));
} catch (TallyInputError $error) {
    fwrite(STDERR, $error->getMessage() . "\n");
    exit(1);
}
