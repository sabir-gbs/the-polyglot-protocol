<?php

declare(strict_types=1);

require __DIR__ . '/../src/Tally.php';

function tally(string $input): string
{
    $stream = fopen('php://memory', 'r+');
    fwrite($stream, $input);
    rewind($stream);
    return Tally::report($stream);
}

function check(string $input, string $expected): void
{
    $actual = tally($input);
    if ($actual !== $expected) {
        throw new RuntimeException(var_export($input, true) . ' gave ' . var_export($actual, true));
    }
}

function rejects(string $input): void
{
    try {
        tally($input);
    } catch (TallyInputError) {
        return;
    }
    throw new RuntimeException('accepted ' . var_export($input, true));
}

check('', '');
check("pen,2\nink,1\npen,3\n", "ink,1\npen,5\n");
check("9,1\n10,1\n007,1\n7,1\n", "007,1\n10,1\n7,1\n9,1\n");
rejects("a,9223372036854775807\na,1\n");
rejects("a,-1\n");
