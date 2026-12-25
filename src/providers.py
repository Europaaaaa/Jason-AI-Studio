"""Offline capability plans: no credentials, requests, billable actions or auto fallback."""
import json
from pathlib import Path
def read():
    cfg=json.loads(Path(__file__).with_name('providers.json').read_text('utf-8'))
    if cfg.get('cloud_submission_enabled') is not False:raise ValueError('Offline build: cannot enable provider submission via config')
    return cfg['providers']
def describe(spec):
    name=spec['backend']
    if name=='mock':return {'kind':'local','can_submit':False,'estimated_charge_fen':0}
    item=read()[name]
    violations=[]
    if spec['mode'] not in item['capabilities']:violations.append('该后端的当前基线不支持此模式')
    if 'durations_sec' in item and spec['duration'] not in item['durations_sec']:violations.append('该模型只允许 5、10、15 秒')
    recipe={'mode':spec['mode'],'ratio':spec['ratio'],'resolution':spec['resolution'],'fps':spec['fps'],'duration':spec['duration'],'refs':spec['refs']}
    return {'connection':'not_connected','budget_limit_fen':0,'workflow_recipe':recipe,'workflow_verified':False,'kind':'configuration_only','backend':name,'model':item['model'] if spec['model']=='auto' else spec['model'],'can_submit':False,'cloud_cost_unknown':True,'release_gate':item['release_gate'],'incompatible':violations,'generate_audio':False}
def reconcile(*,submission_attempted,provider_task_id):
    if provider_task_id:return 'poll_existing_only'
    if submission_attempted:return 'hold_unknown_no_resubmit'
    return 'await_explicit_approval'
