using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace TimesheetEval;

/// <summary>A rejected input line; the message starts with its line number.</summary>
public sealed class TimesheetInputException(string message) : Exception(message);

/// <summary>Sums hours per name and ISO week from <c>name;date;hours</c> lines.</summary>
public static partial class Timesheet
{
    /// <summary>Builds the whole report, or throws for the first bad line.</summary>
    public static string Report(TextReader input)
    {
        var days = new Dictionary<(string Name, DateOnly Date), decimal>();
        var number = 0;
        while (input.ReadLine() is { } line)
        {
            number++;
            if (line.Length > 0)
            {
                Add(days, line, number);
            }
        }

        return Render(days);
    }

    private static void Add(Dictionary<(string Name, DateOnly Date), decimal> days, string line, int number)
    {
        var parts = line.Split(';');
        if (parts.Length != 3
            || string.IsNullOrWhiteSpace(parts[0])
            || !DateOnly.TryParseExact(
                parts[1], "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var date)
            || !HoursPattern().IsMatch(parts[2])
            || !decimal.TryParse(
                parts[2], NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var hours)
            || hours <= 0m
            || hours > 24m)
        {
            throw new TimesheetInputException($"line {number}: expected name;yyyy-MM-dd;hours");
        }

        var key = (parts[0], date);
        var total = days.GetValueOrDefault(key) + hours;
        if (total > 24m)
        {
            throw new TimesheetInputException($"line {number}: more than 24 hours in one day");
        }

        days[key] = total;
    }

    private static string Render(Dictionary<(string Name, DateOnly Date), decimal> days)
    {
        var weeks = days
            .GroupBy(day =>
            {
                var moment = day.Key.Date.ToDateTime(TimeOnly.MinValue);
                // ISO week-year, not calendar year: 2027-01-01 is in 2026-W53.
                return (day.Key.Name, Year: ISOWeek.GetYear(moment), Week: ISOWeek.GetWeekOfYear(moment));
            })
            .OrderBy(week => week.Key.Name, StringComparer.Ordinal)
            .ThenBy(week => week.Key.Year)
            .ThenBy(week => week.Key.Week);

        var report = new StringBuilder();
        foreach (var week in weeks)
        {
            var total = week.Sum(day => day.Value);
            report.Append(
                CultureInfo.InvariantCulture,
                $"{week.Key.Name};{week.Key.Year:D4}-W{week.Key.Week:D2};{total:F2}\n");
        }

        return report.ToString();
    }

    [GeneratedRegex(@"\A[0-9]+(\.[0-9]{1,2})?\z")]
    private static partial Regex HoursPattern();
}
