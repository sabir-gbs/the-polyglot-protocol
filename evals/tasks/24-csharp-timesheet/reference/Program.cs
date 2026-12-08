using TimesheetEval;

try
{
    Console.Out.Write(Timesheet.Report(Console.In));
    return 0;
}
catch (TimesheetInputException error)
{
    Console.Error.WriteLine(error.Message);
    return 1;
}
