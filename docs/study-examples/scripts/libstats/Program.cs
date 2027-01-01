// LibStats: computes every regression statistic used in the study example reports
// with the LinearRegression.Pvalues library (NuGet, version 2.4.1).
//
// Usage: LibStats <requests.csv> <results.csv>
//
// Request columns (invariant culture):
//   id     request identifier, copied to the output
//   op     describe | fit | predict | mergecheck
//   curve  linear | power   (power = log-log fit, ln y = a + b ln x)
//   level  confidence level for intervals, e.g. 0.95
//   points space-separated x:y pairs
//   grid   space-separated x values (predict only)
//   parts  for mergecheck: points split into parts separated by '|'
//
// Output: one row per request (predict: one row per grid value).
using System.Globalization;
using LinearRegression;

if (args.Length != 2) { Console.Error.WriteLine("usage: LibStats <requests.csv> <results.csv>"); return 1; }
var ic = CultureInfo.InvariantCulture;
string F(double v) => double.IsNaN(v) ? "NaN" : v.ToString("R", ic);

static List<string> SplitCsv(string line)
{
    var res = new List<string>(); var cur = new System.Text.StringBuilder(); bool q = false;
    for (int i = 0; i < line.Length; i++)
    {
        char c = line[i];
        if (q) { if (c == '"') { if (i + 1 < line.Length && line[i + 1] == '"') { cur.Append('"'); i++; } else q = false; } else cur.Append(c); }
        else if (c == '"') q = true;
        else if (c == ',') { res.Add(cur.ToString()); cur.Clear(); }
        else cur.Append(c);
    }
    res.Add(cur.ToString());
    return res;
}
static string Q(string s) => "\"" + s.Replace("\"", "\"\"") + "\"";

List<(double x, double y)> Pts(string s)
{
    var l = new List<(double, double)>();
    foreach (var tok in s.Split(' ', StringSplitOptions.RemoveEmptyEntries))
    {
        var p = tok.Split(':');
        l.Add((double.Parse(p[0], ic), double.Parse(p[1], ic)));
    }
    return l;
}

var lines = File.ReadAllLines(args[0]);
var header = SplitCsv(lines[0]);
int ix(string n) => header.IndexOf(n);
var outp = new List<string> { "id,op,x,n,mean_y,sd_y,min_y,max_y,slope,intercept,r,slope_se,slope_ci_low,slope_ci_high,p_value,resid_se,fit,pi_low,pi_high,mr_low,mr_high,merge_max_abs_diff" };
for (int li = 1; li < lines.Length; li++)
{
    if (string.IsNullOrWhiteSpace(lines[li])) continue;
    var f = SplitCsv(lines[li]);
    string id = f[ix("id")], op = f[ix("op")], curve = f[ix("curve")];
    double level = ix("level") >= 0 && f[ix("level")] != "" ? double.Parse(f[ix("level")], ic) : 0.95;
    var cf = curve == "power" ? CurveFit.Power : CurveFit.Linear;
    bool pw = curve == "power";
    string Row(string x, string n, string meanY, string sdY, string minY, string maxY, string slope, string intercept, string r, string sse, string cil, string cih, string p, string rse, string fit, string pil, string pih, string mrl, string mrh, string md)
        => string.Join(",", new[] { Q(id), Q(op), x, n, meanY, sdY, minY, maxY, slope, intercept, r, sse, cil, cih, p, rse, fit, pil, pih, mrl, mrh, md });
    string E = "";
    if (op == "describe")
    {
        var pts = Pts(f[ix("points")]);
        var rp = new RegressionPvalue(pts.Select(t => (0.0, t.y)).ToList());
        outp.Add(Row(E, F(rp.N), F(rp.MeanY), F(rp.StdDevY), F(rp.MinY), F(rp.MaxY), E, E, E, E, E, E, E, E, E, E, E, E, E, E));
    }
    else if (op == "fit")
    {
        var pts = Pts(f[ix("points")]);
        var rp = new RegressionPvalue(pts, cf);
        var ci = rp.ConfidenceInterval(level);
        outp.Add(Row(E, F(rp.N), F(rp.MeanY), F(rp.StdDevY), F(rp.MinY), F(rp.MaxY), F(rp.Slope), F(rp.YIntercept), F(rp.Correlation), F(rp.SlopeStandardError), F(ci.Lower), F(ci.Upper), F(rp.PValue), F(rp.ResidualStandardError), E, E, E, E, E, E));
    }
    else if (op == "predict")
    {
        var pts = Pts(f[ix("points")]);
        var rp = new RegressionPvalue(pts, cf);
        foreach (var g in f[ix("grid")].Split(' ', StringSplitOptions.RemoveEmptyEntries))
        {
            double x = double.Parse(g, ic);
            double fit = rp.PredictY(x);
            var pi = pw ? rp.CurvePredictionInterval(x, level) : rp.PredictionInterval(x, level);
            var mr = pw ? rp.CurveMeanResponseInterval(x, level) : rp.MeanResponseInterval(x, level);
            outp.Add(Row(F(x), F(rp.N), E, E, E, E, F(rp.Slope), F(rp.YIntercept), E, E, E, E, E, F(rp.ResidualStandardError), F(fit), F(pi.Lower), F(pi.Upper), F(mr.Lower), F(mr.Upper), E));
        }
    }
    else if (op == "mergecheck")
    {
        var parts = f[ix("parts")].Split('|');
        Regression? merged = null;
        var all = new List<(double x, double y)>();
        foreach (var part in parts)
        {
            var pts = Pts(part);
            all.AddRange(pts);
            var reg = new Regression(pts, cf);
            merged = merged is null ? reg : merged.Merge(reg);
        }
        var whole = new Regression(all, cf);
        double md = double.NaN;
        if (merged is not null)
        {
            md = 0;
            foreach (var (a, b) in new[] { (merged.N, whole.N), (merged.Sx, whole.Sx), (merged.Sy, whole.Sy), (merged.Sx2, whole.Sx2), (merged.Sy2, whole.Sy2), (merged.Sxy, whole.Sxy), (merged.Slope, whole.Slope), (merged.YIntercept, whole.YIntercept) })
            {
                double d = Math.Abs(a - b);
                if (double.IsNaN(d)) { if (!(double.IsNaN(a) && double.IsNaN(b))) md = double.NaN; }
                else md = Math.Max(md, d / Math.Max(1.0, Math.Abs(b)));
            }
        }
        outp.Add(Row(E, F(whole.N), E, E, E, E, F(whole.Slope), F(whole.YIntercept), F(whole.Correlation), E, E, E, E, E, E, E, E, E, E, F(md)));
    }
    else throw new ArgumentException("unknown op " + op);
}
File.WriteAllLines(args[1], outp);
return 0;
