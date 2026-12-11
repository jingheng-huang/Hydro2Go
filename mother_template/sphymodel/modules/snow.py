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
import numpy as np
try:
    from utilities.load_configure import read_map_or_float
    from utilities.melt_temperature import MELT_TEMPERATURE_METHODS, negative_degrees, positive_degrees
except ModuleNotFoundError as exc:
    if exc.name != 'utilities':
        raise
    from mother_template.sphymodel.utilities.load_configure import read_map_or_float
    from mother_template.sphymodel.utilities.melt_temperature import (MELT_TEMPERATURE_METHODS, negative_degrees,
                                                                      positive_degrees)
print('snow module imported')

#-Function to calculate the potential snow melt
def PotSnowMelt(pcr, temp, ddfs):
    melt = pcr.max(0, temp) * ddfs
    return melt

#-Melt temperature with a diurnal cycle ([SNOW] MeltTemperature = diurnal): mean of max(T, 0) over a
# sinusoidal cycle around the daily mean, amplitude (Tmax-Tmin)/2 (utilities/melt_temperature.positive_degrees).
def DiurnalMeltTemperature(pcr, temp, amplitude):
    t = pcr.pcr2numpy(pcr.spatial(pcr.scalar(temp)), np.nan)
    a = pcr.pcr2numpy(pcr.spatial(pcr.scalar(amplitude)), np.nan)
    pdd = positive_degrees(t, a, 'diurnal')
    return pcr.numpy2pcr(pcr.Scalar, np.where(np.isfinite(t), pdd, -9999.0), -9999.0)

#-Degrees below 0 degC of the day for refreezing: diurnal = negative part of the same daily
# cycle (utilities/melt_temperature.negative_degrees), mean = max(-T, 0).
def FreezeDegrees(pcr, temp, amplitude, method):
    if method != 'diurnal':
        return pcr.max(-temp, 0)
    t = pcr.pcr2numpy(pcr.spatial(pcr.scalar(temp)), np.nan)
    a = pcr.pcr2numpy(pcr.spatial(pcr.scalar(amplitude)), np.nan)
    ndd = negative_degrees(t, a, 'diurnal')
    return pcr.numpy2pcr(pcr.Scalar, np.where(np.isfinite(t), ndd, -9999.0), -9999.0)

#-Continuous refreezing: CFR x DDFS x degrees below 0 degC of the day, at most the
# liquid water of the snowpack (HBV refreezing, Seibert and Vis, 2012).
def ContinuousRefreeze(pcr, liquid, cfr, ddfs, freezedeg):
    return pcr.min(cfr * ddfs * freezedeg, liquid)

#-Function to calculate the actual snow melt
def ActSnowMelt(pcr, snowstore, potmelt):
    melt = pcr.min(snowstore, potmelt)
    return melt

#-Function that updates the snow storage ([SNOW] Refreeze = sphy): below 0 degC the liquid water and
# the rain on the snowpack (frozenrain, only with Tcrit < 0) freeze into the solid store
def SnowStoreUpdate(pcr, snowstore, snow, actmelt, temp, snowwatstore, frozenrain=0):
    snowstore = snowstore + snow - actmelt + pcr.ifthenelse(temp < 0, pcr.scalar(snowwatstore) + frozenrain, 0)
    return snowstore

#-Function that determines the maximum amount of water that can be stored in the snowpack
def MaxSnowWatStorage(snowsc, snowstore):
    maxsnowwatstore = snowsc * snowstore
    return maxsnowwatstore

#-Function to calculate the actual snow water storage ([SNOW] Refreeze = sphy)
def SnowWatStorage(pcr, temp, maxsnowwatstore, snowwatstore, actmelt, rain):
    snowwatstore = pcr.ifthenelse(temp < 0, 0, pcr.min(maxsnowwatstore, snowwatstore + actmelt + rain))
    return snowwatstore

#-Function to calculate the total snow storage (snowstore + snowwatstore)
def TotSnowStorage(snowstore, snowwatstore, snowfrac, rainfrac):
    totalsnowstore = (snowstore + snowwatstore) * (snowfrac + rainfrac)
    return totalsnowstore

#-Function to calculate snow runoff before infiltration ([SNOW] Refreeze = sphy)
def SnowR(pcr, snowwatstore, maxsnowwatstore, actmelt, rain, oldsnowwatstore):
    has_snowpack_water = (maxsnowwatstore > 0) | (actmelt > 0) | (oldsnowwatstore > 0)
    snowpack_releases = (snowwatstore == maxsnowwatstore) & has_snowpack_water
    snowr_noinfil = pcr.ifthenelse(
        snowpack_releases,
        pcr.max((actmelt + rain) - (snowwatstore - oldsnowwatstore), 0),
        0,
    )
    return snowr_noinfil


#-Rain-origin part of the snowpack liquid water and of its outflow: rain on the snowpack and
# meltwater are well mixed in the liquid store, so the outflow carries the rain share as rain runoff.
# With the SPHY refreezing the whole liquid store refreezes below 0 degC and its rain part is emptied.
def SnowWatRainSplit(pcr, temp, oldsnowwatstore, oldsnowwatrain, actmelt, rain, snowwatstore, snowr_noinfil,
                     sphy_freeze):
    liquid = oldsnowwatstore + actmelt + rain
    rain_liquid = pcr.min(pcr.max(oldsnowwatrain, 0), oldsnowwatstore) + rain
    share = pcr.ifthenelse(liquid > 0, pcr.min(rain_liquid / pcr.max(liquid, 1e-12), 1), 0)
    if sphy_freeze:
        share = pcr.ifthenelse(temp < 0, 0, share)
    snowwatrain = snowwatstore * share
    snowr_rain = snowr_noinfil * share
    return snowwatrain, snowr_rain, share


#-Fraction of precipitation falling as snow in the rain-snow transition band.
def SnowPhaseFraction(pcr, temp, tsnow, train):
    snow_fraction = (train - temp) / (train - tsnow)
    snow_fraction = pcr.min(pcr.max(snow_fraction, 0), 1)
    return snow_fraction


#-Smallest non-glacier fraction of a cell that keeps its own snowpack; on a smaller sliver the snow
# goes to the glacier snowpack of the cell and receives no redistributed snow.
SNOW_MIN_NONGLAC_FRAC = 0.01

def _basin_mean_mm(self, pcr, value):
    """Basin mean of a cell-average map: sum(value * F) / sum(F) (reporting.basin_mean)."""
    from utilities.reporting import basin_mean
    return basin_mean(self, pcr, pcr.cover(value, 0))


#-Snow on a (nearly) fully glacierised cell (non-glacier fraction <= SNOW_MIN_NONGLAC_FRAC) moves daily
# to the cell's glacier snowpack, conserving the cell mean. Returns (snowstore, cell-mean snow for the glacier).
def SnowToOwnGlacier(self, pcr, snowstore):
    nonglac = pcr.max(1 - self.GlacFrac, 0)
    sliver = (nonglac <= SNOW_MIN_NONGLAC_FRAC) & (self.GlacFrac > 0)
    to_glacier = pcr.ifthenelse(sliver, snowstore * nonglac, pcr.scalar(0))
    return pcr.ifthenelse(sliver, pcr.scalar(0), snowstore), to_glacier


#-Gravitational snow redistribution (SnowRedistFLAG): solid snow above SnowMaxSWE [mm, local] moves one
# cell down the flow direction per day, onto the glacier snowpack of a (nearly) fully glacierised
# downstream cell, and leaves as snowmelt runoff at a pit on days above 0 degC. The volume
# sum(SnowStore x nonglac x F x A) is conserved apart from the pit release; the liquid store stays.
def RedistributeSnow(self, pcr, snowstore, temp=None):
    nonglac = pcr.max(1 - self.GlacFrac, 0)
    has_snowpack = nonglac > SNOW_MIN_NONGLAC_FRAC
    pit = pcr.pit(self.FlowDir) != 0
    downstream_nonglac = pcr.downstream(self.FlowDir, nonglac)
    to_land = (~pit) & (downstream_nonglac > SNOW_MIN_NONGLAC_FRAC)
    to_glacier = (~pit) & (downstream_nonglac <= SNOW_MIN_NONGLAC_FRAC)
    weighted = self.BasinFracActive
    if weighted:
        frac = self.BasinFrac
        downstream_in_basin = pcr.downstream(self.FlowDir, frac) > 1e-6
        to_land = to_land & downstream_in_basin
        to_glacier = to_glacier & downstream_in_basin
    #-pit release only on warm days; excess without a destination today stays in place
    pit_release = pit if temp is None else pit & (temp > 0)
    has_snowpack = has_snowpack & (pit_release | to_land | to_glacier)
    excess_local = pcr.ifthenelse(has_snowpack, pcr.max(snowstore - self.SnowMaxSWE, 0), pcr.scalar(0))
    excess_cell = excess_local * nonglac
    if weighted:
        #-move volume: send excess x F, the receiver divides by its own F
        excess_vol = excess_cell * frac
        frac_floor = pcr.max(frac, 1e-12)
        received_cell = pcr.cover(pcr.upstream(self.FlowDir, pcr.ifthenelse(to_land, excess_vol, pcr.scalar(0))), 0) / frac_floor
        to_glacier_cell = pcr.cover(pcr.upstream(self.FlowDir, pcr.ifthenelse(to_glacier, excess_vol, pcr.scalar(0))), 0) / frac_floor
    else:
        received_cell = pcr.cover(pcr.upstream(self.FlowDir, pcr.ifthenelse(to_land, excess_cell, pcr.scalar(0))), 0)
        to_glacier_cell = pcr.cover(
            pcr.upstream(self.FlowDir, pcr.ifthenelse(to_glacier, excess_cell, pcr.scalar(0))), 0)
    received_local = pcr.ifthenelse(nonglac > SNOW_MIN_NONGLAC_FRAC, received_cell / pcr.max(nonglac, 1e-12), pcr.scalar(0))
    #-cell means [mm]; SnowRedistOut includes the pit release
    self.SnowRedistOut = excess_cell
    self.SnowRedistIn = received_cell
    self.SnowRedistToGlacier = to_glacier_cell
    self.SnowRedistRelease = pcr.ifthenelse(pit_release, excess_cell, pcr.scalar(0))
    return snowstore - excess_local + received_local


#-Snow spin-up check (no state change): per spin-up year the basin-mean non-glacier snow storage,
# its annual minimum (the perennial store), precipitation and redistribution fluxes. A warning is printed
# when the annual minimum of the last spin-up year grows by more than SNOW_SPINUP_MAX_GROWTH_FRAC or
# SNOW_SPINUP_MAX_GROWTH_MM.
SNOW_SPINUP_CHECK_FILE = 'snow_spinup_check.csv'
SNOW_SPINUP_MAX_GROWTH_FRAC = 0.20
SNOW_SPINUP_MAX_GROWTH_MM = 50.0
#-below this start storage [mm] the relative growth is undefined
SNOW_SPINUP_EMPTY_MM = 0.01
SNOW_SPINUP_COLUMNS = ['year', 'days', 'swe_start_mm', 'swe_end_mm', 'swe_change_mm', 'swe_change_frac',
                       'swe_min_mm', 'p_nonglacier_mm', 'snow_redist_out_mm', 'snow_redist_to_glacier_mm',
                       'snow_pit_release_mm', 'redist_out_p_ratio', 'spinup_years']


def _spinup_new_year(self):
    self.SnowSpinupAcc = {'days': 0, 'p_nonglacier_mm': 0., 'snow_redist_out_mm': 0.,
                          'snow_redist_to_glacier_mm': 0., 'snow_pit_release_mm': 0.,
                          'swe_min_mm': float('inf')}


def _nonglacier_swe(self, pcr):
    """Basin-mean non-glacier snow storage: (SnowStore + SnowWatStore) x non-glacier fraction, mm."""
    nonglac = pcr.max(1 - self.GlacFrac, 0)
    return _basin_mean_mm(self, pcr, (self.SnowStore + self.SnowWatStore) * nonglac)


def spinup_growth(swe_start, swe_end):
    """Growth of the snow store over a year: (change mm, change fraction, too large)."""
    change = swe_end - swe_start
    if swe_start > SNOW_SPINUP_EMPTY_MM:
        frac = change / swe_start
        fast = frac > SNOW_SPINUP_MAX_GROWTH_FRAC
    else:
        #-(almost) empty store: no relative change, any growth counts
        frac = float('nan')
        fast = True
    too_large = change > SNOW_SPINUP_MAX_GROWTH_MM or (change > 1.0 and fast)
    return change, frac, too_large


def spinup_accumulate(self, pcr, precip_nonglacier):
    """Sum the day's non-glacier precipitation and redistribution fluxes (basin means, mm)."""
    if self.curdate.year >= self.outputStartYear:
        return
    acc = getattr(self, 'SnowSpinupAcc', None)
    if acc is None:
        _spinup_new_year(self)
        acc = self.SnowSpinupAcc
    acc['days'] += 1
    acc['swe_min_mm'] = min(acc['swe_min_mm'], _nonglacier_swe(self, pcr))
    acc['p_nonglacier_mm'] += _basin_mean_mm(self, pcr, precip_nonglacier)
    if self.SnowRedistFLAG == 1:
        acc['snow_redist_out_mm'] += _basin_mean_mm(self, pcr, self.SnowRedistOut)
        acc['snow_redist_to_glacier_mm'] += _basin_mean_mm(self, pcr, self.SnowRedistToGlacier)
        acc['snow_pit_release_mm'] += _basin_mean_mm(self, pcr, self.SnowRedistRelease)


def report_spinup_snow(self, pcr):
    if not (self.curdate.month == 1 and self.curdate.day == 1):
        return
    output_start = self.outputStartYear
    if not (self.startYear <= self.curdate.year <= output_start):
        return
    swe = _nonglacier_swe(self, pcr)
    print('Snow storage {} (non-glacier SWE x non-glacier fraction, basin mean): {:.1f} mm'.format(
        self.curdate.strftime('%Y-%m-%d'), swe))
    rows = self.__dict__.setdefault('SnowSpinupRows', [])
    acc = getattr(self, 'SnowSpinupAcc', None)
    if acc is not None and acc['days'] > 0 and rows:
        #-close the previous spin-up year
        prev = rows[-1]
        prev['days'] = acc['days']
        prev['swe_end_mm'] = swe
        prev['swe_change_mm'], prev['swe_change_frac'], _ = spinup_growth(prev['swe_start_mm'], swe)
        prev['swe_min_mm'] = acc['swe_min_mm']
        for key in ('p_nonglacier_mm', 'snow_redist_out_mm', 'snow_redist_to_glacier_mm', 'snow_pit_release_mm'):
            prev[key] = acc[key]
        prev['redist_out_p_ratio'] = (acc['snow_redist_out_mm'] / acc['p_nonglacier_mm']
                                      if acc['p_nonglacier_mm'] > 0 else float('nan'))
    if self.curdate.year < output_start:
        rows.append({'year': self.curdate.year, 'swe_start_mm': swe})
        _spinup_new_year(self)
        return
    #-first output day: write the table and judge the last spin-up year
    if not rows or 'swe_end_mm' not in rows[-1]:
        return
    path = os.path.join(self.outpath, SNOW_SPINUP_CHECK_FILE)
    with open(path, 'w', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(SNOW_SPINUP_COLUMNS)
        for row in rows:
            writer.writerow([row['year'], row['days']] +
                            ['' if row[c] != row[c] else '{:.4f}'.format(row[c]) for c in SNOW_SPINUP_COLUMNS[2:12]] +
                            [self.spinUpYears])
    last = rows[-1]
    ratio = last['redist_out_p_ratio']
    ratio_text = ('{:.1%} of the non-glacier precipitation left cells as redistributed snow'.format(ratio)
                  if ratio == ratio else 'no redistribution')
    if len(rows) < 2:
        print('Snow spin-up check: one spin-up year only, the perennial store cannot be compared between years; '
              'lowest snow storage in {} {:.1f} mm; {} in {}. Details in {}'.format(
                  last['year'], last['swe_min_mm'], ratio_text, last['year'], path))
        return
    before = rows[-2]
    change, frac, too_large = spinup_growth(before['swe_min_mm'], last['swe_min_mm'])
    if too_large:
        print('Warning: the perennial non-glacier snow store is not in balance at the end of the spin-up: the '
              'lowest snow storage of the year was {:.1f} mm in {} and {:.1f} mm in {} ({:+.1f} mm, {}), more '
              'than {:.0f} mm or {:.0%}; {} in {}. Outputs start from a snow store that is still filling (snow '
              'above the snowline is pumped downhill by SNOW/SnowMaxSWE); consider more TIMING/spinupyears. '
              'See {}'.format(
                  before['swe_min_mm'], before['year'], last['swe_min_mm'], last['year'], change,
                  '{:+.0%}'.format(frac) if frac == frac else 'from zero',
                  SNOW_SPINUP_MAX_GROWTH_MM, SNOW_SPINUP_MAX_GROWTH_FRAC, ratio_text, last['year'], path))
    else:
        print('Snow spin-up check: lowest non-glacier snow storage of the year {:.1f} mm in {} and {:.1f} mm in '
              '{} ({:+.1f} mm), in balance (no growth above {:.0f} mm or {:.0%}; a decrease passes); perennial '
              'store {:.1f} mm; {} in {}. Details in {}'.format(
                  before['swe_min_mm'], before['year'], last['swe_min_mm'], last['year'], change,
                  SNOW_SPINUP_MAX_GROWTH_MM, SNOW_SPINUP_MAX_GROWTH_FRAC, last['swe_min_mm'], ratio_text,
                  last['year'], path))


SNOW_REFREEZE_METHODS = ('continuous', 'sphy')


#-init snow processes
def init(self, pcr, config):
    pars = ['Tcrit','SnowSC','DDFS']
    for i in pars:
        setattr(self, i, read_map_or_float(self, pcr, config, 'SNOW', i))
    #-Upper end of the rain-snow transition band [degC]
    raw_train = config.get('SNOW', 'TRain').strip()
    try:
        self.TRain = float(raw_train)
    except ValueError as exc:
        raise ValueError("[SNOW] TRain = {!r} is not a number (degC).".format(raw_train)) from exc
    try:
        tcrit_scalar = float(self.Tcrit)
    except Exception:
        tcrit_scalar = None
    if tcrit_scalar is not None and self.TRain <= tcrit_scalar:
        raise ValueError('SNOW/TRain must be greater than SNOW/Tcrit for rain-snow partitioning.')
    #-Refreezing of the snowpack liquid water: continuous (CFR x DDFS x degrees below 0 degC) or sphy
    # (below a daily mean of 0 degC the whole liquid store refreezes)
    self.SnowRefreeze = config.get('SNOW', 'Refreeze').strip().lower()
    if self.SnowRefreeze not in SNOW_REFREEZE_METHODS:
        raise ValueError("[SNOW] Refreeze must be continuous or sphy, got {!r}.".format(self.SnowRefreeze))
    if self.SnowRefreeze == 'continuous':
        #-refreezing coefficient [-]
        self.CFR = read_map_or_float(self, pcr, config, 'SNOW', 'CFR')
        if isinstance(self.CFR, float) and self.CFR < 0:
            raise ValueError('[SNOW] CFR must not be negative, got {!r}.'.format(self.CFR))
    #-Melt temperature: diurnal (sinusoidal cycle around the daily mean, amplitude (Tmax-Tmin)/2) or mean (daily mean)
    self.SnowMeltTemperature = config.get('SNOW', 'MeltTemperature').strip().lower()
    if self.SnowMeltTemperature not in MELT_TEMPERATURE_METHODS:
        raise ValueError("[SNOW] MeltTemperature must be mean or diurnal, got {!r}.".format(self.SnowMeltTemperature))
    self.SnowRedistFLAG = config.getint('SNOW', 'SnowRedistFLAG')
    if self.SnowRedistFLAG == 1:
        self.SnowMaxSWE = config.getfloat('SNOW', 'SnowMaxSWE')
        if self.SnowMaxSWE <= 0:
            raise ValueError('SNOW/SnowMaxSWE must be positive (mm w.e.).')

#-initial snow processes
def initial(self, pcr, config):
    self.SnowStore = read_map_or_float(self, pcr, config, 'SNOW_INIT', 'SnowIni')
    #-initial water stored in snowpack
    self.SnowWatStore = read_map_or_float(self, pcr, config, 'SNOW_INIT', 'SnowWatStore')
    #-rain-origin part of SnowWatStore (mm); initial liquid water counts as meltwater
    self.SnowWatRain = self.SnowWatStore * 0
    self.TotalSnowStore = self.SnowStore + self.SnowWatStore
    #-snow redistribution fluxes of the day (cell means, mm); see RedistributeSnow
    self.SnowRedistRelease = pcr.scalar(0)
    self.SnowRedistOut = pcr.scalar(0)
    self.SnowRedistIn = pcr.scalar(0)
    self.SnowRedistToGlacier = pcr.scalar(0)
    self.SnowToGlacier = pcr.scalar(0)

#-dynamic snow processes for the non-glacier fraction of each model cell.
def dynamic(self, pcr, Temp, Precip, Snow_GLAC, ActSnowMelt_GLAC, SnowFrac, RainFrac):
    #-Snow and rain differentiation with a linear transition band.
    SnowPhaseFrac = self.snow.SnowPhaseFraction(pcr, Temp, self.Tcrit, self.TRain)
    Snow = Precip * SnowPhaseFrac
    Rain = Precip * (1 - SnowPhaseFrac)
    #-Report snowfall: TotSnow = non-glacier part [mm local], TotSnowF = whole cell (non-glacier + glacier)
    self.reporting.reporting(self, pcr, 'TotSnow', Snow)
    self.reporting.reporting(self, pcr, 'TotSnowF', Snow * (1-self.GlacFrac) + Snow_GLAC)
    #-Spin-up diagnostic (no state change)
    if self.spinUpYears > 0:
        self.snow.report_spinup_snow(self, pcr)
    #-Rain enters the snowpack's liquid store only where a snowpack existed at the start of the day;
    # on snow-free ground it goes to the root zone (RainFrac in sphy.py).
    OldSnowStore = self.SnowStore
    RainOnSnowpack = pcr.ifthenelse(OldSnowStore > 0, Rain, pcr.scalar(0))
    continuous = self.SnowRefreeze == 'continuous'
    if not continuous:
        #-SPHY refreezing: rain on the snowpack on a day below 0 degC (only with Tcrit < 0) freezes into
        # the solid store with the liquid water
        FrozenRain = pcr.ifthenelse(Temp < 0, RainOnSnowpack, pcr.scalar(0))
        RainOnSnowpack = RainOnSnowpack - FrozenRain
    #-Snow melt
    if self.SnowMeltTemperature == 'diurnal':
        MeltTemp = self.snow.DiurnalMeltTemperature(pcr, Temp, self.TempHalfRange)
    else:
        MeltTemp = Temp
    PotSnowMelt = self.snow.PotSnowMelt(pcr, MeltTemp, self.DDFS)
    #-Today's snowfall joins the snowpack before melt. On ground that was snow free at the start of
    # the day this melt leaves as snowpack outflow over the whole non-glacier part.
    MeltableSnow = self.SnowStore + Snow
    ActSnowMelt = self.snow.ActSnowMelt(pcr, MeltableSnow, PotSnowMelt)
    if continuous:
        #-Continuous refreezing: melt and rain on the snowpack join the liquid store, of which
        # CFR x DDFS x degrees below 0 degC refreeze.
        FreezeDeg = self.snow.FreezeDegrees(pcr, Temp, self.TempHalfRange, self.SnowMeltTemperature)
        OldSnowWatStore = self.SnowWatStore
        SnowLiquid = OldSnowWatStore + ActSnowMelt + RainOnSnowpack
        Refreeze = self.snow.ContinuousRefreeze(pcr, SnowLiquid, self.CFR, self.DDFS, FreezeDeg)
        self.SnowRefreezeCell = Refreeze * (1-self.GlacFrac) + getattr(self, 'SnowRefreeze_GLAC', 0)
        self.SnowStore = MeltableSnow - ActSnowMelt + Refreeze
    else:
        #-SPHY refreezing: melt on a day with a mean below 0 degC (diurnal melt temperature) leaves as
        # outflow, as the liquid store refreezes on such a day
        ColdDayMelt = pcr.ifthenelse(Temp < 0, ActSnowMelt, pcr.scalar(0))
        StoredMelt = ActSnowMelt - ColdDayMelt
        Refreeze = pcr.ifthenelse(Temp < 0, pcr.scalar(self.SnowWatStore) + FrozenRain, pcr.scalar(0))
        self.SnowRefreezeCell = Refreeze * (1-self.GlacFrac) + getattr(self, 'SnowRefreeze_GLAC', 0)
        self.SnowStore = self.snow.SnowStoreUpdate(pcr, self.SnowStore, Snow, ActSnowMelt, Temp, self.SnowWatStore, FrozenRain)
    #-Snow transfers between cells and to the glacier snowpack (cell means, mm).
    self.SnowRedistRelease = pcr.scalar(0)
    self.SnowToGlacier = pcr.scalar(0)
    if self.GlacFLAG == 1:
        self.SnowStore, self.SnowToGlacier = self.snow.SnowToOwnGlacier(self, pcr, self.SnowStore)
    if self.SnowRedistFLAG == 1:
        self.SnowStore = self.snow.RedistributeSnow(self, pcr, self.SnowStore, Temp)
        if self.GlacFLAG == 1:
            self.SnowToGlacier = self.SnowToGlacier + self.SnowRedistToGlacier
    if self.GlacFLAG == 1:
        unplaced = self.glacier.add_snow(self, pcr, self.SnowToGlacier)
        #-A cell without glacier rows cannot take glacier snow: it stays on the non-glacier part.
        nonglac = pcr.max(1 - self.GlacFrac, 0)
        self.SnowStore = self.SnowStore + pcr.ifthenelse(nonglac > 0, unplaced / pcr.max(nonglac, 1e-12), pcr.scalar(0))
        self.SnowToGlacier = self.SnowToGlacier - unplaced
    #-Spin-up diagnostic: yearly sums of non-glacier precipitation and redistribution fluxes
    if self.spinUpYears > 0:
        self.snow.spinup_accumulate(self, pcr, Precip * pcr.max(1 - self.GlacFrac, 0))
    #-Report snow melt: TotSnowMelt = non-glacier snowpack [mm local]; TotSnowMeltF below = whole cell
    self.reporting.reporting(self, pcr, 'TotSnowMelt', ActSnowMelt)
    #-Gross melt of the solid stores: non-glacier part + glacier snowpack + pit release
    self.SnowMeltLand = ActSnowMelt * (1-self.GlacFrac)
    self.SnowMeltGlacier = ActSnowMelt_GLAC
    self.SnowMeltCell = self.SnowMeltLand + ActSnowMelt_GLAC + self.SnowRedistRelease
    self.reporting.reporting(self, pcr, 'TotSnowMeltF', self.SnowMeltCell)
    #-Maximum liquid water the snowpack holds: SnowSC x solid snow
    MaxSnowWatStore = self.snow.MaxSnowWatStorage(self.SnowSC, self.SnowStore)
    if continuous:
        #-The liquid water left after refreezing fills the store; the rest is the snowpack outflow.
        SnowLiquid = SnowLiquid - Refreeze
        self.SnowWatStore = pcr.min(MaxSnowWatStore, SnowLiquid)
    else:
        #-Below 0 degC the liquid water was refrozen into SnowStore above and is not released again
        OldSnowWatStore = pcr.ifthenelse(Temp < 0, pcr.scalar(0), self.SnowWatStore)
        self.SnowWatStore = self.snow.SnowWatStorage(pcr, Temp, MaxSnowWatStore, self.SnowWatStore, StoredMelt, RainOnSnowpack)
    #-Changes in total water storage in snow (SnowStore and SnowWatStore); snowfrac + rainfrac = non-glacier fraction
    OldTotalSnowStore = self.TotalSnowStore
    self.TotalSnowStore = self.snow.TotSnowStorage(self.SnowStore, self.SnowWatStore, SnowFrac, RainFrac) + self.TotalSnowStore_GLAC  # for entire cell
    #-Report Snow storage
    self.reporting.reporting(self, pcr, 'StorSnow', self.TotalSnowStore)
    #-Determine if cell is covered with snow
    SnowCover = pcr.ifthenelse(self.TotalSnowStore > 0, pcr.scalar(1), pcr.scalar(0))
    self.reporting.reporting(self, pcr, 'SCover', SnowCover)
    #-Snowpack outflow (local mm) and its rain part
    if continuous:
        SnowR_noinfil = SnowLiquid - self.SnowWatStore
        StoredMelt = ActSnowMelt
    else:
        SnowR_noinfil = self.snow.SnowR(pcr, self.SnowWatStore, MaxSnowWatStore, StoredMelt, RainOnSnowpack, OldSnowWatStore) + ColdDayMelt
    self.SnowWatRain, self.SnowR_rain_noinfil, self.SnowpackOutflowRainShare = self.snow.SnowWatRainSplit(
        pcr, Temp, OldSnowWatStore, self.SnowWatRain, StoredMelt, RainOnSnowpack, self.SnowWatStore, SnowR_noinfil,
        sphy_freeze=not continuous)
    return Rain, SnowR_noinfil, OldTotalSnowStore
