
"""Reporting-table outputs (maps, period averages and time series) of the model variables."""
import os
from utilities import map_output


def _map(self, pcr, value, var, period, date, map_path, cell_methods='', fname=None):
    """One reporting-table map (output/maps_<period>.nc or map_path); long_name = comment of the row."""
    long_name = getattr(self, 'ReportLongNames', {}).get(fname or var, var)
    map_output.write(self, pcr, value, var, period, date, self.outpath + 'maps_' + period + '.nc', map_path,
                     long_name=long_name, cell_methods=cell_methods)


def tss_output_prefix(model, filename):
    """Return a relative TSS prefix that points to the configured output directory."""
    outpath = os.path.abspath(model.outpath)
    os.makedirs(outpath, exist_ok=True)
    return os.path.relpath(os.path.join(outpath, filename), os.getcwd())


def _output_years(self, month=None):
    """Output years (of one month, 1-12) up to the end date; a partly simulated last year counts by its share."""
    end = self.enddate
    before = end.year - self.outputStartYear
    if month is None:
        ydays = 366 if self.calendar.isleap(end.year) else 365
        return before + end.timetuple().tm_yday / ydays
    if month < end.month:
        return before + 1
    if month > end.month:
        return before
    return before + end.day / self.calendar.monthrange(end.year, month)[1]


def _period_ends(self, month=None):
    """Number of month ends (of that month) or year ends in the output period up to the end date."""
    end = self.enddate
    before = end.year - self.outputStartYear
    if month is None:
        return before + (1 if (end.month, end.day) == (12, 31) else 0)
    last = self.calendar.monthrange(end.year, month)[1]
    return before + (1 if month < end.month or (month == end.month and end.day == last) else 0)


POINT = 'time: point (last day of the period)'
METHODS = {'flux': 'time: sum', 'state': POINT, 'mean': 'time: mean'}


def REPM(self, pcr, tot, var, fname, outops, TSS=False, MAP=False, AVG=False, kind='flux'):
    """One output option of a reporting-table row.

    kind: flux = period sum, state = value on the last day, mean = period mean (row_kind). The avg column
    is the period mean; MS/YS = mean over the years of the period values; MA/YA = mean daily value.
    """
    dim = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if self.calendar.isleap(self.curdate.year):
        dim[1] = 29

    if self.calendar.isleap(self.curdate.year):
        ydays = 366
    else:
        ydays = 365
    reporting_active = self.output_active()

    def period_value(total, days):
        return {'flux': total, 'state': var, 'mean': total / days}[kind]

    if outops == 'Day':
        if TSS and reporting_active:
            TSS.sample(var)
        if MAP and reporting_active:
            file_date = self.curdate.strftime('%Y-%m-%d')
            outfile = self.outpath + fname + '_' + file_date + '.map'
            _map(self, pcr, var, fname, 'daily', self.curdate, outfile)
        tot = 0

    elif outops == 'Month':
        if not reporting_active:
            return 0
        tot = tot + var
        if self.curdate.day == dim[self.curdate.month-1]:
            value = period_value(tot, dim[self.curdate.month-1])
            if TSS:
                TSS.sample(value)
            file_date = self.curdate.strftime('%Y-%m')
            if MAP:
                _map(self, pcr, value, fname, 'monthly', self.curdate,
                     self.outpath + fname + '_' + file_date + '.map', METHODS[kind])
            if AVG:
                _map(self, pcr, tot / dim[self.curdate.month-1], fname + '_mean', 'monthly', self.curdate,
                     self.outpath + fname + '_mean_' + file_date + '.map', 'time: mean', fname)
            tot = 0
        _flush_tss(self, TSS)

    elif outops == 'Year':
        if not reporting_active:
            return 0
        tot = tot + var
        if self.timecalc.julian(self)[0] == ydays:
            value = period_value(tot, ydays)
            if TSS:
                TSS.sample(value)
            file_date = str(self.curdate.year)
            if MAP:
                _map(self, pcr, value, fname, 'annual', self.curdate,
                     self.outpath + fname + '_' + file_date + '.map', METHODS[kind])
            if AVG:
                _map(self, pcr, tot / ydays, fname + '_mean', 'annual', self.curdate,
                     self.outpath + fname + '_mean_' + file_date + '.map', 'time: mean', fname)
            tot = 0
        _flush_tss(self, TSS)

    #-multi-year statistics of the output period, written on the last day of the run
    elif outops in ('MonthSum', 'MonthAvg'):
        mean_of_days = outops == 'MonthAvg' or kind == 'mean'
        state_end = outops == 'MonthSum' and kind == 'state'
        if reporting_active:
            if mean_of_days:
                tot[self.curdate.month-1] = tot[self.curdate.month-1] + var / dim[self.curdate.month-1]
            elif not state_end or self.curdate.day == dim[self.curdate.month-1]:
                tot[self.curdate.month-1] = tot[self.curdate.month-1] + var
        if self.curdate == self.enddate:
            label = 'SumM' if outops == 'MonthSum' else 'AvgM'
            for month in range(1, 13):
                # mean of the month-end values for a state, else per (partly) simulated month
                years = _period_ends(self, month) if state_end else _output_years(self, month)
                if years > 0:
                    name = fname + label + str(month).zfill(2)
                    _map(self, pcr, tot[month-1] / years, name, 'summary', None, self.outpath + name + '.map',
                         fname=fname)

    elif outops in ('YearSum', 'YearAvg'):
        mean_of_days = outops == 'YearAvg' or kind == 'mean'
        state_end = outops == 'YearSum' and kind == 'state'
        if reporting_active:
            if mean_of_days:
                tot = tot + var / ydays
            elif not state_end or self.timecalc.julian(self)[0] == ydays:
                tot = tot + var
        if self.curdate == self.enddate:
            name = fname + ('SumY' if outops == 'YearSum' else 'AvgY')
            years = _period_ends(self) if state_end else _output_years(self)
            if years > 0:
                _map(self, pcr, tot / years, name, 'summary', None, self.outpath + name + '.map', fname=fname)

    else:
        #-Final: the output period as a whole
        if reporting_active:
            tot = tot + var
        if self.curdate == self.enddate:
            first = max(self.startdate, self.datetime.datetime(self.outputStartYear, 1, 1))
            days = (self.enddate - first).days + 1
            _map(self, pcr, period_value(tot, days), fname, 'summary', None, self.outpath + fname + '.map',
                 METHODS[kind])
            tot = 0
    return tot


def _flush_tss(self, TSS):
    """Write a monthly/annual time series on the last day of a run that ends inside a period."""
    if TSS and self.curdate == self.enddate and self.output_active():
        TSS._writeTssFile()


def row_kind(name):
    """flux, state or mean: how a reporting-table row aggregates a period (see REPM)."""
    if name.startswith('Stor') or name == 'GWL' or name in ('GlacFracOld', 'GlacFracNew'):
        return 'state'
    if name.endswith('RAtot') or name in ('BasinTair', 'PlantStress'):
        return 'mean'
    return 'flux'


OUTOPS = ['Day', 'Month', 'Year', 'Final', 'MonthSum', 'YearSum', 'MonthAvg', 'YearAvg']


def _report_plan(self, tot):
    """Active (outops, TSS, MAP, AVG) entries of a variable, cached after initial()."""
    plans = self.__dict__.setdefault('_ReportPlan', {})
    plan = plans.get(tot)
    if plan is None:
        plan = []
        for outops in OUTOPS:
            TSS = getattr(self, tot + '_' + outops + 'TS', False)
            MAP = getattr(self, tot + '_' + outops + '_map', False)
            AVG = getattr(self, tot + '_' + outops + '_avg', False)
            if TSS or MAP or AVG:
                plan.append((outops, TSS, MAP, AVG))
        if getattr(self, '_ReportingInitialised', False):
            plans[tot] = plan
    return plan


#-Function to report a variable with all its configured outputs
def reporting(self, pcr, tot, var):
    plan = _report_plan(self, tot)
    if not plan:
        return
    fname = getattr(self, tot + '_fname')
    kind = row_kind(tot)
    for outops, TSS, MAP, AVG in plan:
        setattr(self, tot + '_' + outops, REPM(self, pcr, getattr(self, tot + '_' + outops), var, fname, outops, TSS, MAP, AVG,
                                               kind))

#-read reporting from csv file
def initial(self, csv, pcrm):
    #-set reporting options and read initial values
    with open(self.inpath + self.RepTab, 'r', encoding='utf-8') as f:
        next(f) # skip headings
        reader = csv.reader(f, delimiter=',')
        for row in reader:
            if row[0][:1] != '#':
                i = row[0]
                mapoutops = row[1]
                avgoutops = row[2]
                TSoutops = row[3]
                if mapoutops == 'NONE' and avgoutops == 'NONE' and TSoutops == 'NONE':
                    print(i + ' will NOT be reported')
                else:
                    print(i + ' will be reported')
                    fname = row[4]
                    setattr(self, i+'_fname', fname)
                    comment = row[5].strip() if len(row) > 5 else ''
                    self.__dict__.setdefault('ReportLongNames', {})[fname] = comment if comment else i
                    setattr(self, i, 0.)
                    if mapoutops != 'NONE':
                        mapoutops = mapoutops.split("+")
                        for j in mapoutops:
                            if j == 'D':
                                setattr(self, i+'_Day', eval('self.'+i))
                                setattr(self, i+'_Day_map', 1)
                            elif j == 'M':
                                setattr(self, i+'_Month', eval('self.'+i))
                                setattr(self, i+'_Month_map', 1)
                            elif j == 'Y':
                                setattr(self, i+'_Year', eval('self.'+i))
                                setattr(self, i+'_Year_map', 1)
                            elif j == 'MS':
                                setattr(self, i+'_MonthSum', {m: self.DEM * 0 for m in range(0, 13, 1)})
                                setattr(self, i+'_MonthSum_map', 1)
                            elif j == 'YS':
                                setattr(self, i+'_YearSum', eval('self.'+i))
                                setattr(self, i+'_YearSum_map', 1)
                            else:
                                setattr(self, i+'_Final', eval('self.'+i))
                                setattr(self, i+'_Final_map', 1)
                    if avgoutops != 'NONE':
                        avgoutops = avgoutops.split("+")
                        for j in avgoutops:
                            if j == 'M':
                                setattr(self, i+'_Month', eval('self.'+i))
                                setattr(self, i+'_Month_avg', 1)
                            elif j == 'Y':
                                setattr(self, i+'_Year', eval('self.'+i))
                                setattr(self, i+'_Year_avg', 1)
                            elif j == 'MA':
                                setattr(self, i+'_MonthAvg', {m: self.DEM * 0 for m in range(0, 13, 1)})
                                setattr(self, i+'_MonthAvg_avg', 1)
                            elif j == 'YA':
                                setattr(self, i+'_YearAvg', eval('self.'+i))
                                setattr(self, i+'_YearAvg_avg', 1)
                    if TSoutops != 'NONE':
                        TSoutops = TSoutops.split("+")
                        for j in TSoutops:
                            if j == 'D':
                                setattr(self, i+'_Day', eval('self.'+i))
                                setattr(self, i+'_DayTS', pcrm.TimeoutputTimeseries(tss_output_prefix(self, fname + 'DTS'), self, self.Locations, noHeader=False))
                            elif j == 'M':
                                setattr(self, i+'_Month', eval('self.'+i))
                                setattr(self, i+'_MonthTS', pcrm.TimeoutputTimeseries(tss_output_prefix(self, fname + 'MTS'), self, self.Locations, noHeader=False))
                            elif j == 'Y':
                                setattr(self, i+'_Year', eval('self.'+i))
                                setattr(self, i+'_YearTS', pcrm.TimeoutputTimeseries(tss_output_prefix(self, fname + 'YTS'), self, self.Locations, noHeader=False))
    self._ReportingInitialised = True
    self._ReportPlan = {}


def _basin_weight(self, pcr, weight=1):
    """weight * F, or weight unchanged when basin-fraction weighting is off."""
    if getattr(self, 'BasinFracActive', False):
        return pcr.scalar(weight) * self.BasinFrac
    return pcr.scalar(weight)


def basin_weight_map(self, pcr):
    """F on the clone (1 when weighting is off; MV outside the clone)."""
    frac = self.__dict__.get('BasinFrac')
    if frac is None:
        frac = pcr.scalar(self.clone)
    return frac


def basin_weight_total(self, pcr):
    """maptotal(F): the number of clone cells when weighting is off (cached)."""
    frac = basin_weight_map(self, pcr)
    cached = self.__dict__.get('_BasinWeightTotal')
    if cached is None or cached[0] is not frac:
        cached = self._BasinWeightTotal = (frac, pcr.cellvalue(pcr.maptotal(frac), 1)[0])
    return cached[1]


def basin_mean(self, pcr, value):
    """Basin mean maptotal(value * F) / maptotal(F); value in mm over the in-basin part of a cell."""
    total = pcr.cellvalue(pcr.maptotal(basin_weight_map(self, pcr) * value), 1)[0]
    area = basin_weight_total(self, pcr)
    return total / area if area > 0 else 0.0


def upstream_mean(self, pcr, value, weight=1):
    """Upstream mean catchmenttotal(value * weight * F) / catchmenttotal(weight * F)."""
    w = _basin_weight(self, pcr, weight)
    if getattr(self, 'BasinFracActive', False) or not (isinstance(weight, (int, float)) and weight == 1):
        numerator = pcr.catchmenttotal(pcr.scalar(value) * w, self.FlowDir)
    else:
        numerator = pcr.catchmenttotal(pcr.scalar(value), self.FlowDir)
    denominator = pcr.catchmenttotal(w, self.FlowDir)
    return numerator / pcr.max(denominator, 1e-12)


def report_catchment_climate(self, pcr, glacier_precip, total_precip, temperature):
    """Upstream means of precipitation, glacier precipitation (per glacier area) and air temperature."""
    for name, value, weight in (
        ('BasinGlacPrec', glacier_precip, self.GlacFrac),
        ('BasinPrec', total_precip, 1),
        ('BasinTair', temperature, 1),
    ):
        if not _report_plan(self, name):
            continue
        denominator = pcr.catchmenttotal(_basin_weight(self, pcr, weight), self.FlowDir)
        if getattr(self, 'BasinFracActive', False):
            numerator = pcr.catchmenttotal(pcr.scalar(value) * self.BasinFrac, self.FlowDir)
        else:
            numerator = pcr.catchmenttotal(pcr.scalar(value), self.FlowDir)
        #-undefined without upstream glacier area
        mean = pcr.ifthen(denominator > 0, numerator / pcr.max(denominator, 1e-12))
        reporting(self, pcr, name, mean)
