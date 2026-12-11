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

try:
    from utilities.load_configure import read_map_or_float
except ModuleNotFoundError as exc:
    if exc.name != 'utilities':
        raise
    from mother_template.sphymodel.utilities.load_configure import read_map_or_float
print('routing module imported')

#-Linear-reservoir routing: q [mm d-1] over cellarea [m2] (cell area x basin fraction F) -> rr [m3 s-1];
# ra = (1 - kx) accuflux(rr) + kx ra(t-1)
def ROUT(pcr, q, oldq, flowdir, kx, cellarea):
    rr = (q * 0.001 * cellarea) / (24*3600)
    ra = pcr.accuflux(flowdir, rr)
    ra = (1 - kx) * ra + kx * oldq
    return ra


#-init routing processes
def init(self, pcr, config):
    self.FlowDir = pcr.readmap(self.inpath + config.get('ROUTING','flowdir'))
    self.kx = read_map_or_float(self, pcr, config, 'ROUTING', 'kx')


#-initial conditions routing
def _read_init_state(self, pcr, config, option):
    """[ROUT_INIT] option as a number [m3/s] or a map; None when the key is absent or blank."""
    if not config.has_option('ROUT_INIT', option) or not str(config.get('ROUT_INIT', option)).strip():
        return None
    return read_map_or_float(self, pcr, config, 'ROUT_INIT', option)


def initial(self, pcr, config):
    #-initial routed total runoff
    qra = _read_init_state(self, pcr, config, 'QRA_init')
    self.QRAold = 0 if qra is None else qra
    #-initial routed runoff of the components; a component without <name>RA_init is not routed
    not_routed = []
    for i in COMPONENTS:
        state = _read_init_state(self, pcr, config, i + 'RA_init')
        if state is None:
            setattr(self, i + 'RA_FLAG', False)
            not_routed.append(i)
        else:
            setattr(self, i + 'RAold', state)
            setattr(self, i + 'RA_FLAG', True)
    if not_routed:
        print('Routing: [ROUT_INIT] {} not set; the component(s) {} are not routed and their RAtot output '
              'is not written.'.format(', '.join(i + 'RA_init' for i in not_routed), ', '.join(not_routed)))

# GlacIceMelt: glacier ice-melt runoff only (GlacF x ice melt; no glacier snowmelt,
# no rain on the glacier), a part of Glac (GlacR) and of GlacNoSnow (GlacIceR = ice
# melt + rain on snow-free glacier ice).
COMPONENTS = ['RootR', 'RootD', 'Rain', 'Snow', 'SnowWithGlac', 'Glac', 'GlacNoSnow', 'GlacIceMelt',
              'Base', 'Base1', 'Base2']
# Model attribute holding the local (mm) runoff of each routed component.
COMPONENT_SOURCE = {'RootR': 'RootRR', 'RootD': 'RootDR', 'Rain': 'RainR', 'Snow': 'SnowR',
                    'SnowWithGlac': 'SnowWithGlacR', 'Glac': 'GlacR', 'GlacNoSnow': 'GlacNoSnowR',
                    'GlacIceMelt': 'GlacIceMeltR',
                    'Base': 'BaseR', 'Base1': 'Base1R', 'Base2': 'Base2R'}


def _component_is_used(self, name):
    """True when a reporting row or an mm time series uses the routed component."""
    if getattr(self, name + 'RA_FLAG', False) != 1:
        return False
    if self.reporting._report_plan(self, name + 'RAtot'):
        return True
    if self.mm_rep_FLAG == 1 and hasattr(self, 'Q' + name.upper() + 'SubBasinTSS'):
        return True
    return False


def _routed_components(self):
    cached = self.__dict__.get('_RoutedComponents')
    if cached is None:
        cached = [name for name in COMPONENTS if _component_is_used(self, name)]
        skipped = [name for name in COMPONENTS if getattr(self, name + 'RA_FLAG', False) == 1 and name not in cached]
        if skipped:
            print('Routing: components without any output are not routed: {}'.format(', '.join(skipped)))
        self._RoutedComponents = cached
    return cached


#-routed Q [m3 s-1] -> mm d-1 over the upstream in-basin area
def _sample_mm(self, pcr, tss_name, routed):
    tss = getattr(self, tss_name, None)
    if tss is not None:
        tss.sample(((routed * 3600 * 24) / pcr.catchmenttotal(self.CellAreaEff, self.FlowDir)) * 1000)


#-dynamic routing processes
def dynamic(self, pcr, TotR):
    #-Rout total runoff
    area = self.CellAreaEff
    Q = self.routing.ROUT(pcr, TotR, self.QRAold, self.FlowDir, self.kx, area)
    self.QRAold = Q
    self.reporting.reporting(self, pcr, 'QallRAtot', Q)
    if self.mm_rep_FLAG == 1 and self.QTOT_mm_FLAG == 1:
        _sample_mm(self, pcr, 'QTOTSubBasinTSS', Q)
    #-Routing of surface runoff, root drainage, rain, snow, glacier and baseflow
    for i in _routed_components(self):
        value = getattr(self, COMPONENT_SOURCE[i])
        ParsRA = self.routing.ROUT(pcr, value, getattr(self, i + 'RAold'), self.FlowDir, self.kx, area)
        setattr(self, i + 'RAold', ParsRA)
        self.reporting.reporting(self, pcr, i + 'RAtot', ParsRA)
        if self.mm_rep_FLAG == 1 and getattr(self, 'Q' + i.upper() + '_mm_FLAG', 0) == 1:
            _sample_mm(self, pcr, 'Q' + i.upper() + 'SubBasinTSS', ParsRA)

    return Q
