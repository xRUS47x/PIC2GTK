"""Version-independent, validated form preferences; never contain source images."""
from pic2gtk.core.integrity import require
from pic2gtk.core.limits import MAX_BUDGET, MAX_SEED_CSS_BYTES

FLAGS={'auto_chains','cooperative','async_cooperation','cost_aware','dynamic_budget',
       'quality_depth','adaptive_math','remove_overlay','reuse','remember'}
NUMBERS={'budget':(32,MAX_BUDGET),'chains':(1,32),'seed':(0,2**32-5_000_000),
         'extra':(2,MAX_BUDGET),'expand_extra':(0,MAX_BUDGET),'expand_count':(2,32),
         'active_worker_limit':(1,32),'sw':(2,512),'sh':(2,512)}
CHOICES={'profile':{'auto','fast','balanced','quality','custom'},
         'zoom':{'fit','1','2','4','8','16'},'theme':{'dark','light'}}
TEXTS={'seedcss','selector'}

def validate_form(v):
    require(type(v) is dict and set(v)=={'updated','values'}, 'Form preferences')
    require(type(v['updated']) is int and 0<=v['updated']<=2**53-1, 'Preferences timestamp')
    values=v['values']
    require(type(values) is dict and set(values)<=FLAGS|set(NUMBERS)|set(CHOICES)|TEXTS,
            'Preference fields')
    for key,value in values.items():
        if key in FLAGS:
            require(type(value) is bool,'Boolean preference')
        elif key in NUMBERS:
            lo,hi=NUMBERS[key]
            require(type(value) is int and lo<=value<=hi,'Numeric preference: '+key)
        elif key in CHOICES:
            require(isinstance(value,str) and value in CHOICES[key],'Choice preference: '+key)
        else:
            require(isinstance(value,str) and len(value.encode())<=MAX_SEED_CSS_BYTES,'CSS preference size')
    return v
