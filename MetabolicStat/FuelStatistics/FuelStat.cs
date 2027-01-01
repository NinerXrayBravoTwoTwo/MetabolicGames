using LinearRegression;
using System.Reflection.Metadata;

namespace MetabolicStat.FuelStatistics;

public class FuelStat : Regression, IFuelStat
{
    public FuelStat(string name)
    {
        Name = name;
    }

    public FuelStat(string name, double x, double y) : base(x, y / TimeSpan.TicksPerDay)
    {
        Name = name;
    }

    public FuelStat(string name, FuelStat cloneMe) : base(cloneMe)
    {
        Name = name;
        InterpolatedCount = cloneMe.InterpolatedCount;
    }

    public FuelStat(FuelStat cloneMe) : base(cloneMe)
    {
        Name = cloneMe.Name;
        InterpolatedCount = cloneMe.InterpolatedCount;
    }

    public int InterpolatedCount { get; set; }

    /// <summary>
    ///     Copy a merged library Regression into a new FuelStat, keeping this bucket's Name.
    /// </summary>
    private FuelStat(string name, Regression merged, int interpolatedCount) : base(merged)
    {
        Name = name;
        InterpolatedCount = interpolatedCount;
    }

    /// <summary>
    ///     Merge another bucket into this one (additive property of regressions).
    ///     Returns a new FuelStat; neither operand is changed. Name and interpolation count come from this instance,
    ///     as they did when the old in-place Add(Statistic) merged into the receiver.
    /// </summary>
    public FuelStat Merge(FuelStat other)
    {
        return new FuelStat(Name, base.Merge(other), InterpolatedCount);
    }

    public bool IsInterpolated
    {
        set
        {
            if (value) InterpolatedCount++;
        }
        get => InterpolatedCount > 0;
    }

    public static string Header => "index,Interpolations,name,meanX,minX,maxX,StdevY,Variance,slope,Qx2,sqrt(Qx2),N";

    public string Name { get; set; }

    public DateTime FromDateTime => new((long)MinY * TimeSpan.TicksPerDay);

    public DateTime ToDateTime => new((long)MaxY * TimeSpan.TicksPerDay);

    public string DateRange => $"{FromDateTime} -- {ToDateTime}";

    public TimeSpan TimeSpan => ToDateTime - FromDateTime;

    public new void Add(double x, double y)
    {
        base.Add(x, y / TimeSpan.TicksPerDay);
    }

    public new string ToString()
    {
        string result;
        try
        {
            var isInfin = double.IsPositiveInfinity(Slope);
            result = isInfin
                ? $"Nan - {Name} - {N}"
                : $"{FromDateTime.ToShortDateString()},{InterpolatedCount},{Name},{MeanX:F3},{MinX},{MaxX},{StdDevX:F4},{StdDevX:F4},{Slope:F4},{VarianceX:F4},{Math.Sqrt(VarianceX):F4},{N}";
        }
        catch (Exception error)
        {
            result = error.GetType().ToString();
        }

        return result;
    }

    public static string Footer(Regression stat)
    {
        //var midBucket = new DateTime((long)stat.MeanY() );
        var minDate = new DateTime((long)stat.MinY);
        var maxDate = new DateTime((long)stat.MaxY);
        return
            $"stat-of-LRs,,{minDate:d}-{maxDate.ToShortDateString()},{stat.MeanX:F2},{stat.MinX:F3},{stat.MaxX:F3},{stat.StdDevX:F3},,{stat.Slope:F3},{stat.VarianceX:F3},{Math.Sqrt(stat.VarianceX):F3},{stat.N:N1}";
    }

    double IFuelStat.MeanX
    {
        get => MeanX;
    }

    double IFuelStat.MeanY
    {
        get => MeanY;
    }
}