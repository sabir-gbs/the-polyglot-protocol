using TimesheetEval;

var actual = Timesheet.Report(new StringReader(
    "ana;2026-03-02;8\nana;2026-03-03;7\nbo;2026-03-02;4\n"));
if (actual != "ana;2026-W10;15.00\nbo;2026-W10;4.00\n")
{
    throw new InvalidOperationException(actual);
}
