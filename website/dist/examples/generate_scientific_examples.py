"""Generate the website examples: fits by CurveMole, figures by samplot.

Use the CurveMole version listed in the accompanying fit reports, and samplot
(https://github.com/borlongioffei/samplot) 0.6 or later. The samplot on PyPI
is a different program: install it from GitHub, for example

    pip install "samplot @ git+https://github.com/borlongioffei/samplot"

Synthetic data; independent Gaussian noise; supplied sigma_y; absolute_sigma=True.
Each fit is written as a CurveMole analysis bundle (export schema 3), which
samplot reads exactly as File > Import CurveMole project does, then exports
the figure as SVG and saves the samplot project (.sam).
"""
from pathlib import Path
import argparse, json, tempfile, numpy as np
import matplotlib
matplotlib.use('Agg')
from curvemole import Curve, Component, Project, Fitter, FitSettings, default_registry, __version__
from curvemole.core.functions import formula_definition
from curvemole.core.serialization import save_project, load_project
from curvemole.core.data import CurveState
from curvemole.core.export import BundleExportSelection, export_bundle
from samplot import curvemole as samplot_curvemole, projectio as samplot_projectio, render as samplot_render
from samplot.defaults import VERSION as SAMPLOT_VERSION
from samplot.model import Dataset as SamplotDataset, Project as SamplotProject
parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument('--output', type=Path, default=Path.cwd()/'curvemole-examples')
OUT=parser.parse_args().output; OUT.mkdir(parents=True,exist_ok=True)

# Website colours (dark theme); samplot settings sections -> keys
INK,MUTED,FRAME,PAPER,ACCENT='#b8c8d6','#94a9ba','#405161','#111c27','#9bf3cd'
DATA_COLOUR,COMPONENT_COLOURS,RESIDUAL_COLOUR='#d8e5ec',['#bca9f6','#eeb886'],'#8ca3b1'


def samplot_figure(bundle_dir, title, xlabel, ylabel, chi, n_points, components):
    """Build the samplot project of one example from CurveMole's analysis bundle."""
    bundle=samplot_curvemole.read_bundle(str(bundle_dir))
    assert bundle.schema==samplot_curvemole.SCHEMA and len(bundle.curves)==1,(bundle.schema,bundle.warnings)
    curve=bundle.curves[0]
    keys={key:role for key,role,*_ in samplot_curvemole.items(curve)}
    selection={key:True for key,role in keys.items() if role in ('data','fit','residual')
               or (role=='component' and components)}
    [(data,nested)]=samplot_curvemole.import_curves(bundle,{curve.id:selection})
    prj=SamplotProject()
    S=prj.settings
    S['figure'].update(width_cm=22.86,height_cm=13.97,facecolor=PAPER,axes_facecolor=PAPER,layout='tight',pad=0.6)
    S['fonts'].update(family='DejaVu Sans')
    S['title'].update(text=title,size=15.0,color='#edf3f4',loc='left',pad=12.0)
    S['xlabel'].update(text=xlabel,size=11.0,color=INK)
    S['ylabel'].update(text=ylabel,size=11.0,color=INK)
    for axis in ('xaxis','yaxis'):
        S[axis].update(labelsize=9.0,tickcolor=MUTED,labelcolor=MUTED,direction='out',mirror=False,
                       major_length=3.5,major_width=0.8,minor='none')
    S['xaxis'].update(margin=0.02)
    S['frame'].update(color=FRAME,linewidth=0.8,top=False,right=False)
    S['grid'].update(major=True,color='#ffffff',linestyle='-',linewidth=0.6,alpha=0.08)
    S['legend'].update(show=True,loc='upper right',size=8.0,textcolor=INK,frame=False,
                       title=f'N = {n_points}   ·   χ²ᵣ = {chi:.2f}',title_size=10.0)
    S['export'].update(svg_text='path',meta_title=f'CurveMole example: {title}',
                       meta_author=f'samplot {SAMPLOT_VERSION}',
                       meta_subject=f'Fit: CurveMole {__version__}; figure: samplot {SAMPLOT_VERSION}; synthetic data')

    y=data.y; top,bottom=float(np.nanmax(y)),float(np.nanmin(y))
    data.style.update(label='Synthetic data ±1σ',kind='scatter',marker='o',markersize=3.1,
                      color=DATA_COLOUR,show_errors=True,capsize=2.0,elinewidth=0.8,zorder=3.0)
    # residuals (data − fit, same units as y) one band below the data, around a zero line
    residual=next(ds for ds in nested if ds.meta['curvemole']['role']=='residual')
    spread=float(np.nanmax(np.abs(residual.y)))
    offset=bottom-1.6*spread-0.08*(top-bottom)
    residual.style.update(kind='scatter',marker='o',markersize=2.6,color=INK,visible=True,
                          y_offset=offset,tag='data − fit',tag_color=MUTED,tag_size=8.0,
                          tag_x=float(np.nanmin(residual.x)),tag_dy=1.3*spread)
    zero=SamplotDataset(columns=[[float(np.nanmin(data.x)),float(np.nanmax(data.x))],[0.0,0.0]],titles=['x','zero'],
                        style={'label':'','in_legend':False,'kind':'line','color':RESIDUAL_COLOUR,
                               'linewidth':0.8,'y_offset':offset,'zorder':1.0},
                        meta={'source':'zero line of the residuals','columns':''})
    comp_index=0
    for ds in nested:
        role=ds.meta['curvemole']['role']
        if role=='fit':
            ds.style.update(label='CurveMole fit',color=ACCENT,linewidth=2.0,zorder=4.0)
        elif role=='component':
            if ds.meta['curvemole']['is_background']:
                ds.style.update(visible=False,in_legend=False)
            else:
                ds.style.update(label=ds.meta['curvemole']['component'],linewidth=1.2,
                                color=COMPONENT_COLOURS[comp_index%len(COMPONENT_COLOURS)])
                comp_index+=1
    for ds in (data,*nested,zero):
        ds.meta['source']=f'{bundle_dir.name} (CurveMole analysis bundle)'
        if ds.meta.get('curvemole'):
            ds.meta['curvemole']['source']=ds.meta['source']
        prj.add_dataset(ds)
    return prj


rng=np.random.default_rng(20261022)
all_data=[]; summaries=[]
scratch=Path(tempfile.mkdtemp(prefix='curvemole-website-bundles-'))
for key in ['spectrum','oscillation','kinetics']:
    project=Project('CurveMole scientific example: '+key)
    if key=='spectrum':
        title='Two Gaussians + linear term'; xlabel='x'; ylabel='y'
        x=np.linspace(600,1400,90); sigma=.025+.018*(x-x.min())/np.ptp(x)
        def gauss(x,a,c,s): return a*np.exp(-.5*((x-c)/s)**2)/(s*np.sqrt(2*np.pi))
        truth=.12+.00013*x+gauss(x,110,880,44)+gauss(x,145,1000,65)
        components=[Component.create('linear',name='Background',initial={'intercept':.1,'slope':.0001}),Component.create('gaussian',name='Band 1',initial={'area':100,'center':865,'sigma':42}),Component.create('gaussian',name='Band 2',initial={'area':130,'center':1020,'sigma':60})]
        components[0].is_background=True
        for c in components[1:]:
            c.parameters['area'].minimum=0;c.parameters['center'].minimum=700;c.parameters['center'].maximum=1200;c.parameters['sigma'].minimum=5;c.parameters['sigma'].maximum=150
        formula='Linear background + two area-normalized Gaussian bands'
    else:
        if key=='oscillation':
            title='Exponentially damped cosine'; xlabel='x'; ylabel='y'
            x=np.linspace(0,12,85);sigma=.038+.022*x/12
            formula='offset + A*exp(-x/tau)*cos(omega*x + phi)'
            truth=.18+1.25*np.exp(-x/5.2)*np.cos(2.5*x+.3)
            initial={'offset':.15,'A':1.1,'tau':4.5,'omega':2.45,'phi':.2}
            bounds={'A':(0,3),'tau':(.2,20),'omega':(1.8,3.2),'phi':(-3.14,3.14),'offset':(-1,1)}
        else:
            title='Difference of exponentials'; xlabel='x'; ylabel='y'
            x=np.linspace(0,16,75);sigma=.025+.035*x/16
            formula='offset + A*(exp(-k_slow*x) - exp(-k_fast*x))'
            truth=.1+2.4*(np.exp(-.16*x)-np.exp(-1.05*x))
            initial={'offset':.08,'A':2.1,'k_slow':.14,'k_fast':.9}
            bounds={'offset':(-.3,.5),'A':(.1,5),'k_slow':(.02,.4),'k_fast':(.5,2)}
        definition=formula_definition('site_'+key,title,formula,defaults=initial,bounds=bounds)
        default_registry().register(definition,replace=True)
        project.custom_functions.append({'identifier':definition.identifier,'display_name':definition.display_name,'kind':definition.kind,**definition.custom_metadata})
        components=[Component.create(definition.identifier,initial=initial)]
    y=truth+rng.normal(0,sigma)
    curve=Curve(title,x,y,sigma_y=sigma,x_label=xlabel,y_label=ylabel,source='Synthetic website example; seed 20261022')
    project.add_curve(curve);model=project.model_for(curve.id)
    for c in components:model.add(c)
    result=Fitter().fit_single(curve,model,FitSettings(use_data_errors=True,absolute_sigma=True))
    assert result.success,(key,result.message)
    for path,est in result.parameters.items():
        p=project.parameter_map()[path];p.standard_error=est.standard_error;p.ci_low=est.ci_low;p.ci_high=est.ci_high
    curve.state=CurveState.FITTED;project.results['last_fit']=result;project.results['fit:'+curve.id]=result
    xx=np.linspace(x.min(),x.max(),650); yy=model.evaluate(xx)
    fitted=model.evaluate(x); residual=(y-fitted)/sigma
    dof=len(x)-len(result.free_parameter_paths); chi=float(np.sum(residual**2)/dof)
    assert np.allclose(fitted,result.curve_outputs[curve.id].fitted)
    np.savetxt(OUT/(key+'.csv'),np.column_stack([x,y,sigma,fitted,residual]),delimiter=',',header='x,y,sigma_y,fit,normalized_residual',comments='')
    save_project(project,OUT/(key+'.fitproj'))
    restored=load_project(OUT/(key+'.fitproj'));assert len(restored.curves)==1
    assert np.allclose(restored.model_for(restored.curves[0].id).evaluate(x),fitted)
    # The figure: CurveMole's analysis bundle, read and drawn by samplot
    bundle_dir=scratch/(key+'-analysis')
    export_bundle(restored,bundle_dir,selection=BundleExportSelection.none(tidy_table=True,model_grid=True,fit_results=True))
    figure=samplot_figure(bundle_dir,title,xlabel,ylabel,chi,len(x),key=='spectrum')
    data_ds=figure.datasets[0]
    assert np.allclose(np.sort(data_ds.x),x) and np.allclose(data_ds.y[np.argsort(data_ds.x)],y)
    with matplotlib.rc_context({'text.color':ACCENT}):  # legend title (N, χ²ᵣ): samplot has no setting for its colour
        samplot_render.export_figure(figure,str(OUT/(key+'.svg')),'svg')
    samplot_projectio.save_project(figure,str(OUT/(key+'.sam')))
    pars=[{'component':c.name,'name':name,'value':p.value,'standard_error':p.standard_error,'ci_low':p.ci_low,'ci_high':p.ci_high} for c in components for name,p in c.parameters.items()]
    summary={'key':key,'title':title,'engine':'CurveMole '+__version__,'figure':'samplot '+SAMPLOT_VERSION,'formula':formula,'N':len(x),'dof':dof,'reduced_chi_square':chi,'parameters':pars,'settings':{'use_data_errors':True,'absolute_sigma':True,'loss':'linear'},'warnings':result.warnings}
    (OUT/(key+'-fit.json')).write_text(json.dumps(summary,indent=2));summaries.append(summary)
    all_data.append({'key':key,'title':title,'xlabel':xlabel,'ylabel':ylabel,'x':x.tolist(),'y':y.tolist(),'sigma':sigma.tolist(),'xx':xx.tolist(),'fit':yy.tolist(),'chi':round(chi,2)})
    print(key,'success',chi,'warnings',result.warnings)
(OUT/'results.json').write_text(json.dumps(summaries,indent=2))
(OUT/'data.js').write_text('const scientificExamples = '+json.dumps(all_data,separators=(',',':'))+';\n')
