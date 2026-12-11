# The Spatial Processes in HYdrology (SPHY) model:
# A spatially distributed hydrological model 
# Copyright (C) 2013-2019  FutureWater
# Email: sphy@futurewater.nl
#
# Authors (alphabetical order):
# P. Droogers, J. Eekhout, W. Immerzeel, S. Khanal, A. Lutz, G. Simons, W. Terink
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.

import csv
import os
try:
    from utilities.load_configure import read_map_or_float
except ModuleNotFoundError as exc:
    if exc.name != 'utilities':
        raise
    from mother_template.sphymodel.utilities.load_configure import read_map_or_float
print('groundwater module imported')

#-Spin-up balance check (spinup_check): baseflow of the last spin-up year against two references, that year's
# recharge and the mean spin-up recharge, where "recharge" = percolation into the recharge-delay store
# (ActSubPerc + GlacPerc) [mm]. Imbalance = 1 - baseflow / reference: 0 when the two have opposite signs,
# else the one closer to 0; a warning above GW_SPINUP_BALANCE_TOLERANCE.
GW_SPINUP_CHECK_FILE = 'groundwater_spinup_check.csv'
GW_SPINUP_BALANCE_TOLERANCE = 0.10
#-below this annual recharge [mm] no ratio is judged
GW_SPINUP_MIN_RECHARGE_MM = 1.0

#-Function to calculate groundwater recharge
def GroundWaterRecharge(pcr, deltagw, gwrecharge, percolation):

    gwseep = (1 - pcr.exp(-1 / deltagw)) * percolation
    gwrecharge = (pcr.exp(-1 / deltagw) * gwrecharge) + gwseep
    return gwrecharge


#-Function to calculate baseflow
def BaseFlow(pcr, gw, baser, gwrecharge, basethresh, alphagw):
    potential = baser * pcr.exp(-alphagw) + gwrecharge * (1 - pcr.exp(-alphagw))
    available = pcr.max(gw - basethresh, 0)
    baser = pcr.max(pcr.min(potential, available), 0)
    return baser

def LevelAboveBottom(gw, yield_gw):
    """Level above the bottom of the groundwater layer [m] = (Gw1 + Gw2) [mm] / (1000 x YieldGw); diagnostic only."""
    return gw / (1000 * yield_gw)


def report_level(self, pcr):
    """Report GWL, the groundwater level as a negative depth below the surface (m), from self.Gw."""
    _report_lazy(self, pcr, 'GWL', lambda: ((self.SubDepthFlat + self.RootDepthFlat + self.GwDepth) / 1000
                                            - LevelAboveBottom(self.Gw, self.YieldGw)) * -1)


def _report_lazy(self, pcr, name, make):
    """Report make() only where the reporting table uses the variable."""
    if self.reporting._report_plan(self, name):
        self.reporting.reporting(self, pcr, name, make())

#-init groundwater processes
def init(self, pcr, config):
    self.GwDepth = read_map_or_float(self, pcr, config, 'GROUNDW_PARS', 'GwDepth')
    self.deltaGw = read_map_or_float(self, pcr, config, 'GROUNDW_PARS', 'deltaGw')
    self.BaseThresh1 = read_map_or_float(self, pcr, config, 'GROUNDW_PARS', 'BaseThresh1')
    self.alphaGw1 = read_map_or_float(self, pcr, config, 'GROUNDW_PARS', 'alphaGw1')
    self.alphaGw2 = read_map_or_float(self, pcr, config, 'GROUNDW_PARS', 'alphaGw2')
    self.YieldGw = read_map_or_float(self, pcr, config, 'GROUNDW_PARS', 'YieldGw')
    self.SplitGW = read_map_or_float(self, pcr, config, 'GROUNDW_PARS', 'SplitGW')

    self.deltaGw = pcr.max(self.deltaGw, 0.000001)
    self.alphaGw1 = pcr.max(self.alphaGw1, 0.000001)
    self.alphaGw2 = pcr.max(self.alphaGw2, 0.000001)
    self.YieldGw = pcr.max(self.YieldGw, 0.000001)
    self.SplitGW = pcr.max(pcr.min(self.SplitGW, 1), 0)
    #-Steady-state reset of the groundwater states during the spin-up (spinup_reset)
    self.GwSpinupResetFLAG = config.getint('GROUNDW_INIT', 'GwSpinupResetFLAG')
    if self.GwSpinupResetFLAG == 1 and self.spinUpYears < 2:
        raise ValueError(
            'GROUNDW_INIT/GwSpinupResetFLAG = 1 needs TIMING/spinupyears >= 2 (current {}): the '
            'groundwater steady-state reset uses the first spin-up year and the next year rebuilds '
            'the seasonal cycle before outputs start. Increase spinupyears or set the flag to 0.'.format(
                self.spinUpYears))


#-initial conditions groundwater
def initial(self, pcr, config):
    self.GwRecharge = read_map_or_float(self, pcr, config, 'GROUNDW_INIT', 'GwRecharge')
    pars = ['Base1R','Gw1','Base2R','Gw2']
    for i in pars:
        setattr(self, i, read_map_or_float(self, pcr, config, 'GROUNDW_INIT', i))
    self.GwRecharge1 = self.GwRecharge * (1 - self.SplitGW)
    self.GwRecharge2 = self.GwRecharge * self.SplitGW
    self.Gw = self.Gw1 + self.Gw2
    #-mean percolation of the first spin-up year(s), collected for spinup_reset;
    # two averaging years when the spin-up is long enough (>= 4 years)
    self.GwSpinupAvgYears = 2 if self.spinUpYears >= 4 else 1
    self.GwSpinupPercSum = 0.0
    self.GwSpinupPercDays = 0
    self.GwSpinupResetDone = False
    self.GwSpinupResetYear = None
    #-percolation of all spin-up years before the last one (total and per year), for spinup_reset_slow
    self.GwSlowPercSum = 0.0
    self.GwSlowPercDays = 0
    self.GwSlowYearPerc = {}
    self.GwSlowResetDone = False
    #-annual basin-mean recharge and baseflow of every spin-up year (spinup_check)
    self.GwSpinupCheck = []
    _start_spinup_year(self)


def _start_spinup_year(self):
    self.GwCheckPerc = 0.
    self.GwCheckRecharge = 0.
    self.GwCheckBase = 0.
    self.GwCheckDays = 0


def _basin_mean(self, pcr, value):
    #-maptotal(value x F) / maptotal(F) with basin-fraction weighting
    if getattr(self, 'BasinFracActive', False):
        from utilities.reporting import basin_mean
        return basin_mean(self, pcr, value)
    if not hasattr(self, 'GwSpinupCellCount'):
        self.GwSpinupCellCount = pcr.cellvalue(pcr.maptotal(pcr.scalar(self.clone)), 1)[0]
    return pcr.cellvalue(pcr.maptotal(pcr.ifthen(self.clone, pcr.scalar(value))), 1)[0] / self.GwSpinupCellCount


def spinup_balance(rows):
    """Imbalance 1 - baseflow / recharge of the last spin-up year: (same year, mean spin-up, judged).

    judged is 0 when the two have opposite signs, else the smaller one; None when recharge is negligible.
    """
    last = rows[-1]
    days = sum(r['days'] for r in rows)
    mean_recharge = sum(r['recharge_mm'] for r in rows) / days * last['days'] if days else 0.
    if min(last['recharge_mm'], mean_recharge) < GW_SPINUP_MIN_RECHARGE_MM:
        return None, None, None
    same_year = 1. - last['baseflow_mm'] / last['recharge_mm']
    vs_mean = 1. - last['baseflow_mm'] / mean_recharge
    judged = 0. if same_year * vs_mean < 0 else min(same_year, vs_mean, key=abs)
    return same_year, vs_mean, judged


#-Annual groundwater balance during the spin-up, called on 1 January
def spinup_check(self, pcr):
    """Close the previous spin-up year; on the first output day write the annual recharge/baseflow table."""
    if self.GwCheckDays > 0:
        perc = _basin_mean(self, pcr, self.GwCheckPerc)
        recharge = _basin_mean(self, pcr, self.GwCheckRecharge)
        base = _basin_mean(self, pcr, self.GwCheckBase)
        self.GwSpinupCheck.append({
            'year': self.curdate.year - 1, 'days': self.GwCheckDays,
            'recharge_mm': perc, 'baseflow_mm': base,
            'baseflow_recharge_ratio': base / perc if perc > 0 else float('nan'),
            'storage_change_mm': perc - base,
            'recharge_delay_change_mm': perc - recharge,
            'gw_store_change_mm': recharge - base,
            'reset_applied': int(self.GwSpinupResetYear is not None and self.GwSpinupResetYear <= self.curdate.year - 1),
        })
    _start_spinup_year(self)
    if self.curdate.year < self.outputStartYear or not self.GwSpinupCheck:
        return
    rows = self.GwSpinupCheck
    days = sum(r['days'] for r in rows)
    mean_rate = sum(r['recharge_mm'] for r in rows) / days if days else 0.
    for r in rows:
        mean_recharge = mean_rate * r['days']
        r['baseflow_mean_recharge_ratio'] = r['baseflow_mm'] / mean_recharge if mean_recharge > 0 else float('nan')
    path = os.path.join(self.outpath, GW_SPINUP_CHECK_FILE)
    columns = ['year', 'days', 'recharge_mm', 'baseflow_mm', 'baseflow_recharge_ratio',
               'baseflow_mean_recharge_ratio', 'storage_change_mm', 'recharge_delay_change_mm',
               'gw_store_change_mm', 'reset_applied', 'spinup_years']
    with open(path, 'w', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row['year'], row['days']] +
                            ['' if row[c] != row[c] else '{:.4f}'.format(row[c]) for c in columns[2:9]] +
                            [row['reset_applied'], self.spinUpYears])
    last = rows[-1]
    same_year, vs_mean, judged = spinup_balance(rows)
    if judged is None:
        print('Groundwater spin-up check: recharge in the last spin-up year ({}) is {:.2f} mm, '
              'too small to judge; details in {}'.format(last['year'], last['recharge_mm'], path))
    elif abs(judged) > GW_SPINUP_BALANCE_TOLERANCE:
        advice = 'more spin-up years' if self.GwSpinupResetFLAG == 1 else \
            'more spin-up years or GROUNDW_INIT/GwSpinupResetFLAG = 1'
        print('Warning: groundwater is not in balance at the end of the spin-up: in {} baseflow was {:.1f} mm, '
              'recharge {:.1f} mm (mean of the spin-up years {:.1f} mm); baseflow/recharge {:.2f} and {:.2f} '
              'differ from 1 by more than {:.0%}, so the stores are still {}. Outputs may carry a groundwater '
              'drift; consider {}. See {}'.format(
                  last['year'], last['baseflow_mm'], last['recharge_mm'], mean_rate * last['days'],
                  1. - same_year, 1. - vs_mean, GW_SPINUP_BALANCE_TOLERANCE,
                  'filling' if judged > 0 else 'draining', advice, path))
    else:
        print('Groundwater spin-up check: in {} baseflow/recharge = {:.2f} (same year) and {:.2f} (mean spin-up '
              'recharge), in balance (within {:.0%} of a reference or between them); details in {}'.format(
                  last['year'], 1. - same_year, 1. - vs_mean, GW_SPINUP_BALANCE_TOLERANCE, path))


#-Steady-state reset of the groundwater states after the first spin-up year(s)
def spinup_reset(self, pcr):
    """Set the groundwater states to the steady state of the mean percolation of the first spin-up year(s).

    GwRecharge = Base1R + Base2R = mean percolation; Gw1 = Base1R / (1 - exp(-alphaGw1)) + BaseThresh1,
    Gw2 = Base2R / (1 - exp(-alphaGw2)).
    """
    self.GwSpinupResetDone = True
    self.GwSpinupResetYear = self.curdate.year
    if self.GwSpinupPercDays == 0 or self.curdate.year >= self.outputStartYear:
        return
    mean_perc = self.GwSpinupPercSum / self.GwSpinupPercDays
    self.GwRecharge = mean_perc
    self.GwRecharge1 = mean_perc * (1 - self.SplitGW)
    self.GwRecharge2 = mean_perc * self.SplitGW
    self.Base1R = self.GwRecharge1
    self.Base2R = self.GwRecharge2
    self.Gw1 = self.Base1R / (1 - pcr.exp(-self.alphaGw1)) + self.BaseThresh1
    self.Gw2 = self.Base2R / (1 - pcr.exp(-self.alphaGw2))
    self.Gw = self.Gw1 + self.Gw2


#-Annual basin precipitation of the whole forcing record (input/precip_history.csv)
PRECIP_HISTORY_FILE = 'precip_history.csv'


def _read_precip_history(self):
    """{year: (days, P_mm)} from input/precip_history.csv, or {} when the file is absent."""
    path = os.path.join(getattr(self, 'inpath', ''), PRECIP_HISTORY_FILE)
    if not os.path.isfile(path):
        return {}
    with open(path, newline='') as handle:
        return {int(r['year']): (int(r['days']), float(r['P_mm'])) for r in csv.DictReader(handle)}


#-Second reset of the slow layer at the start of the last spin-up year
def spinup_reset_slow(self, pcr):
    """Set the slow layer on 1 January of the last spin-up year from the recharge history.

    Base2R is the exponential filter of the recharge, applied year by year: before the spin-up the
    recharge is scaled from precip_history.csv by the spin-up percolation / precipitation ratio, in the
    spin-up years the simulated percolation; Gw2 = Base2R / (1 - exp(-alphaGw2)).
    """
    self.GwSlowResetDone = True
    if self.GwSlowPercDays == 0 or self.curdate.year >= self.outputStartYear:
        return
    split = self.SplitGW
    mean_perc = self.GwSlowPercSum / self.GwSlowPercDays
    history = _read_precip_history(self)
    spin_years = sorted(self.GwSlowYearPerc)
    early = [y for y in sorted(history) if y < spin_years[0]] if spin_years else []
    spin_days = sum(history[y][0] for y in spin_years if y in history)
    spin_p = sum(history[y][1] for y in spin_years if y in history)
    if early and spin_years and all(y in history for y in spin_years) and spin_p > 0:
        ratio = mean_perc / (spin_p / spin_days)   # percolation per mm/day of precipitation
        early_days = sum(history[y][0] for y in early)
        base = split * ratio * (sum(history[y][1] for y in early) / early_days)
        for year in early:
            days, precip = history[year]
            keep = pcr.exp(-self.alphaGw2 * days)
            base = base * keep + split * ratio * (precip / days) * (1 - keep)
        for year in spin_years:
            total, days = self.GwSlowYearPerc[year]
            keep = pcr.exp(-self.alphaGw2 * days)
            base = base * keep + split * (total / days) * (1 - keep)
        source = 'the recharge history {}-{} (precipitation history before {})'.format(
            early[0], spin_years[-1], spin_years[0])
    else:
        base = mean_perc * split
        source = 'the mean percolation of the {} preceding spin-up year(s) (no {} history)'.format(
            self.curdate.year - self.startYear, PRECIP_HISTORY_FILE)
    self.Base2R = base
    self.Gw2 = self.Base2R / (1 - pcr.exp(-self.alphaGw2))
    self.Gw = self.Gw1 + self.Gw2
    print('Groundwater spin-up: slow layer set on 1 January {} from {}.'.format(self.curdate.year, source))


#-dynamic groundwater processes
def dynamic(self, pcr, ActSubPerc, GlacPerc):
    if self.GwSpinupResetFLAG == 1 and not self.GwSpinupResetDone \
            and self.curdate.year >= self.startYear + self.GwSpinupAvgYears:
        self.groundwater.spinup_reset(self, pcr)
    if self.GwSpinupResetFLAG == 1 and self.spinUpYears >= 3 and not self.GwSlowResetDone \
            and self.curdate.year >= self.outputStartYear - 1:
        self.groundwater.spinup_reset_slow(self, pcr)
    if self.spinUpYears > 0 and self.curdate.month == 1 and self.curdate.day == 1 \
            and self.startYear < self.curdate.year <= self.outputStartYear:
        self.groundwater.spinup_check(self, pcr)
    #-Groundwater recharge
    self.GwPerc = ActSubPerc + GlacPerc
    if self.GwSpinupResetFLAG == 1 and not self.GwSpinupResetDone \
            and self.curdate.year < self.startYear + self.GwSpinupAvgYears:
        self.GwSpinupPercSum = self.GwSpinupPercSum + self.GwPerc
        self.GwSpinupPercDays += 1
    if self.GwSpinupResetFLAG == 1 and not self.GwSlowResetDone \
            and self.curdate.year < self.outputStartYear - 1:
        self.GwSlowPercSum = self.GwSlowPercSum + self.GwPerc
        self.GwSlowPercDays += 1
        total, days = self.GwSlowYearPerc.get(self.curdate.year, (0.0, 0))
        self.GwSlowYearPerc[self.curdate.year] = (total + self.GwPerc, days + 1)
    self.GwRecharge = self.groundwater.GroundWaterRecharge(pcr, self.deltaGw, self.GwRecharge, self.GwPerc)
    self.GwRecharge1 = self.GwRecharge * (1 - self.SplitGW)
    self.GwRecharge2 = self.GwRecharge * self.SplitGW
    
    #-Update groundwater storage
    self.Gw1 = self.Gw1 + self.GwRecharge1
    self.Gw2 = self.Gw2 + self.GwRecharge2
    
    #-Baseflow
    self.Base1R = self.groundwater.BaseFlow(pcr, self.Gw1, self.Base1R, self.GwRecharge1, self.BaseThresh1, self.alphaGw1)
    self.Base2R = self.groundwater.BaseFlow(pcr, self.Gw2, self.Base2R, self.GwRecharge2, 0, self.alphaGw2)

    #-Update groundwater storage
    self.Gw1 = pcr.max(self.Gw1 - self.Base1R, 0)
    self.Gw2 = pcr.max(self.Gw2 - self.Base2R,0)

    #-Total storage
    self.Gw = self.Gw1 + self.Gw2
    self.Gw = pcr.max(self.Gw, 0) 
    self.BaseR = self.Base1R + self.Base2R
    if self.spinUpYears > 0 and self.curdate.year < self.outputStartYear:
        self.GwCheckPerc = self.GwCheckPerc + self.GwPerc
        self.GwCheckRecharge = self.GwCheckRecharge + self.GwRecharge
        self.GwCheckBase = self.GwCheckBase + self.BaseR
        self.GwCheckDays += 1

    #-Report Baseflow
    self.reporting.reporting(self, pcr, 'TotBase1RF', self.Base1R)
    self.reporting.reporting(self, pcr, 'TotBase2RF', self.Base2R)
    self.reporting.reporting(self, pcr, 'TotBaseRF', self.BaseR)
    
    #-Report groundwater storage and recharge
    self.reporting.reporting(self, pcr, 'StorGroundW1', self.Gw1)
    self.reporting.reporting(self, pcr, 'StorGroundW2', self.Gw2)
    self.reporting.reporting(self, pcr, 'StorGroundW', self.Gw)
    
    self.reporting.reporting(self, pcr, 'TotGwRechargeF', self.GwRecharge2 + self.GwRecharge1)
    self.reporting.reporting(self, pcr, 'TotGwRechargeF1', self.GwRecharge1)
    self.reporting.reporting(self, pcr, 'TotGwRechargeF2', self.GwRecharge2)
    
    #-Report the groundwater level implied by the end-of-day storage
    report_level(self, pcr)

