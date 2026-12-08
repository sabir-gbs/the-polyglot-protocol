using TimesheetEval;

static void Check(string input, string expected)
{
    var actual = Timesheet.Report(new StringReader(input));
    if (actual != expected)
    {
        throw new InvalidOperationException($"{input} gave {actual}");
    }
}

Check("", "");
Check("ana;2026-03-02;8\nana;2026-03-03;7\nbo;2026-03-02;4\n", "ana;2026-W10;15.00\nbo;2026-W10;4.00\n");
Check("ana;2027-01-01;7.5\n", "ana;2026-W53;7.50\n");
Check("alice;2026-03-02;1\nZoe;2026-03-02;1\n", "Zoe;2026-W10;1.00\nalice;2026-W10;1.00\n");
