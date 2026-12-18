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

def samplot_figure(bundle_dir, chi, n_points, components):
    """Build the samplot project of one example from CurveMole's analysis bundle.

    samplot's own style: its default graph settings and the styles its CurveMole
    import gives (File > Import CurveMole project). Changed only as in samplot's
    interface: data drawn as dots with error bars, the residual shown and moved
    below the data with a tag, a two-point dataset for its zero line (as made
    with New empty dataset) and legend texts. The datasets are added as samplot's
    import adds them (fit, functions and residual nested under the data, axis labels
    from CurveMole). Only 'source' is rewritten, so that the .sam project does not
    record the temporary folder of the bundle."""
    bundle=samplot_curvemole.read_bundle(str(bundle_dir))
    assert bundle.schema==samplot_curvemole.SCHEMA and len(bundle.curves)==1,(bundle.schema,bundle.warnings)
    curve=bundle.curves[0]
    keys={key:role for key,role,*_ in samplot_curvemole.items(curve)}
    selection={key:True for key,role in keys.items() if role in ('data','fit','residual')
               or (role=='component' and components)}
    [(data,nested)]=samplot_curvemole.import_curves(bundle,{curve.id:selection})
    prj=SamplotProject()
    S=prj.settings
    S['xlabel']['text']=samplot_curvemole.axis_label(curve.x_label,curve.x_unit) or 'x'
    S['ylabel']['text']=samplot_curvemole.axis_label(curve.y_label,curve.y_unit) or 'y'
    S['export'].update(meta_title='CurveMole example',meta_author=f'samplot {SAMPLOT_VERSION}',
                       meta_subject=f'Fit: CurveMole {__version__}; figure: samplot {SAMPLOT_VERSION}; synthetic data')

    y=data.y; top,bottom=float(np.nanmax(y)),float(np.nanmin(y))
    data.style.update(label='Synthetic data ±1σ',kind='scatter',show_errors=True)
    residual=next(ds for ds in nested if ds.meta['curvemole']['role']=='residual')
    spread=float(np.nanmax(np.abs(residual.y)))
    offset=bottom-1.6*spread-0.08*(top-bottom)
    residual.style.update(visible=True,y_offset=offset,tag='data − fit',
                          tag_x=float(np.nanmin(residual.x)),tag_dy=1.4*spread)
    zero=SamplotDataset(columns=[[float(np.nanmin(data.x)),float(np.nanmax(data.x))],[0.0,0.0]],titles=['x','zero'],
                        style={'label':'zero','in_legend':False,'color':residual.style['color'],
                               'linestyle':':','y_offset':offset},
                        meta={'source':'typed in','columns':''})
    for ds in nested:
        if ds.meta['curvemole']['role']=='fit':
            ds.style['label']=f'Fit (N = {n_points}, $\\chi^2_\\mathrm{{r}}$ = {chi:.2f})'
    for ds in (data,*nested):
        ds.meta['source']=ds.meta['curvemole']['source']=f'{bundle_dir.name} (CurveMole analysis bundle)'
    prj.add_dataset(data,assign_color=False,relink=False)
    for ds in nested:
        ds.parent=data.id
        prj.add_dataset(ds,assign_color=False,relink=False)
    prj.relink()
    prj.add_dataset(zero)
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
    figure=samplot_figure(bundle_dir,chi,len(x),key=='spectrum')
    data_ds=figure.datasets[0]
    assert np.allclose(np.sort(data_ds.x),x) and np.allclose(data_ds.y[np.argsort(data_ds.x)],y)
    samplot_render.export_figure(figure,str(OUT/(key+'.svg')),'svg')
    samplot_projectio.save_project(figure,str(OUT/(key+'.sam')))
    pars=[{'component':c.name,'name':name,'value':p.value,'standard_error':p.standard_error,'ci_low':p.ci_low,'ci_high':p.ci_high} for c in components for name,p in c.parameters.items()]
    summary={'key':key,'title':title,'engine':'CurveMole '+__version__,'figure':'samplot '+SAMPLOT_VERSION,'formula':formula,'N':len(x),'dof':dof,'reduced_chi_square':chi,'parameters':pars,'settings':{'use_data_errors':True,'absolute_sigma':True,'loss':'linear'},'warnings':result.warnings}
    (OUT/(key+'-fit.json')).write_text(json.dumps(summary,indent=2));summaries.append(summary)
    all_data.append({'key':key,'title':title,'xlabel':xlabel,'ylabel':ylabel,'x':x.tolist(),'y':y.tolist(),'sigma':sigma.tolist(),'xx':xx.tolist(),'fit':yy.tolist(),'chi':round(chi,2)})
    print(key,'success',chi,'warnings',result.warnings)
(OUT/'results.json').write_text(json.dumps(summaries,indent=2))
(OUT/'data.js').write_text('const scientificExamples = '+json.dumps(all_data,separators=(',',':'))+';\n')
