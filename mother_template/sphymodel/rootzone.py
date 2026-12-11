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

#-Function to calculate surface runoff
def RootRunoff(self, pcr, rainfrac, rain, SnowR_noinfil):
    # Saturation-excess runoff; infiltration capacity = saturated hydraulic conductivity.
    # Rain on snow-free ground and snowpack outflow share the infiltration capacity and the
    # free root-zone storage in proportion to their amounts (local mm over the non-glacier soil).
    Infil_cap = self.RootKsat
    rain_input = pcr.ifthenelse((rainfrac > 0) & (rain > 0), rain, 0)
    snow_input = pcr.max(SnowR_noinfil, 0)
    water_input = rain_input + snow_input
    Infil = pcr.ifthenelse(water_input > 0, pcr.min(water_input, Infil_cap, pcr.max(self.RootSat - self.RootWater, 0)), 0)
    Infil_rain = pcr.ifthenelse(rain_input > 0, Infil * (rain_input / pcr.max(water_input, 1e-30)), 0)
    Infil_snow = pcr.ifthenelse(snow_input > 0, Infil - Infil_rain, 0)

    rootrunoff_rain = pcr.ifthenelse(rainfrac > 0, pcr.max(rain_input - Infil_rain, 0), 0)
    rootrunoff_snow = pcr.ifthenelse(snow_input > 0, pcr.max(snow_input - Infil_snow, 0) , 0)
    return rootrunoff_rain, rootrunoff_snow, Infil_rain, Infil_snow

def RootDrainage(pcr, rootwater, rootdrain, rootfield, rootsat, drainvel, rootTT):
    rootexcess = pcr.max(rootwater - rootfield, 0)
    rootexcessfrac = rootexcess / (rootsat - rootfield)
    rootlat = rootexcessfrac * drainvel
    rootdrainage = pcr.max(rootlat * (1-pcr.exp(-1/rootTT)) + rootdrain * pcr.exp(-1/rootTT), 0)
    return rootdrainage

#-Function to calculate rootzone percolation
def RootPercolation(pcr, rootwater, subwater, rootfield, rootTT, subsat):
    rootexcess = pcr.max(rootwater - rootfield, 0)
    rootperc = rootexcess * (1 - pcr.exp(-1 / rootTT))
    rootperc = pcr.ifthenelse(subwater >= subsat, 0, pcr.min(subsat - subwater, rootperc))
    rootperc = pcr.max(pcr.min(rootperc, rootexcess), 0)
    return rootperc

#-Function to calculate the right fraction between the two fluxes: where the
# potentials together exceed the excess above field capacity, both are scaled
# by excess / (drainage + percolation), so they keep their ratio and sum to the excess.
def CalcFrac(pcr, rootwater, rootfield, rootdrain, rootperc):
    rootexcess = pcr.max(rootwater - rootfield, 0)
    frac = ((rootdrain + rootperc) - rootexcess) / (rootdrain + rootperc)
    rootdrain = rootdrain - (rootdrain * frac)
    rootperc = rootperc - (rootperc * frac)
    return rootdrain, rootperc
