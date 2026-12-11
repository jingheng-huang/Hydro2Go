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

#-Function to calculate the potential evapotranspiration
def ETpot(etr, kc):
    etpot = etr * kc
    return etpot

#-Wet stress (oxygen shortage; Feddes et al., 1978): no reduction up to ROOT_WET_FILL of the way
# from field capacity to saturation, then linear to 0 at saturation. 0.75 is the Feddes h2 = -25 cm
# of a loam (van Genuchten parameters of Carsel and Parrish, 1988).
ROOT_WET_FILL = 0.75

def ETredWet(pcr, rootwater, rootfield, rootsat):
    wet = rootfield + ROOT_WET_FILL * (rootsat - rootfield)
    return pcr.max(pcr.min((rootsat - rootwater) / pcr.max(rootsat - wet, 1e-6), 1), 0)

#-Actual ET of the non-glacier part [mm, local]: only the snow-free share snowfree (0-1) evaporates
def ETact(pcr, etpot, rootwater, rootsat, etreddry, snowfree, rootfield):
    etredwet = ETredWet(pcr, rootwater, rootfield, rootsat)
    etact = pcr.ifthenelse(snowfree > 0, pcr.min(etpot * etreddry * etredwet, rootwater) * snowfree, 0)
    return etact
