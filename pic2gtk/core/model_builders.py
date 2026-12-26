"""Small model constructors shared by renderer profiling and validation."""
import json
from pic2gtk.core.models import validate

def linear(angle,stops):return dict(type='linear',geometry=[angle],stops=stops)
def radial(geometry,stops):return dict(type='radial',geometry=geometry,stops=stops)
def model(bg,layers=(),radius=(0,0),border=None,shadows=()):
    return validate(json.loads(json.dumps(dict(bg=list(bg),layers=list(layers),radius=list(radius),border=border or dict(width=0,color=[0,0,0,0]),shadows=list(shadows)))))
