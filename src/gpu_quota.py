"""Read-only local quota evidence. No cloud SDK, credentials or network calls."""
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
from pathlib import Path
import json,os,re,threading,uuid
TZ=timezone(timedelta(hours=8))
SOURCE='阿里云 PAI-DSW 控制台 · 月度用量'
DEVICE='GPU型号待核实'
LOCK=threading.RLock()
FIELDS={'checked_at','limit_cu','used_cu','rate_cu_per_hour','confirmed'}
class QuotaError(ValueError):pass
def now_beijing():return datetime.now(TZ)
def exact(s,name,optional=False):
    if optional and s in (None,''):return None
    if not isinstance(s,str) or not re.fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,6})?',s):
        raise QuotaError(name+'须为非负普通数字（最多6位小数）')
    d=Decimal(s)
    return format(d.normalize(),'f') if d else '0'
def check_time(v,now):
    if not isinstance(v,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00',v):
        raise QuotaError('核实时间须为北京时间')
    try:t=datetime.fromisoformat(v)
    except ValueError as e:raise QuotaError('核实时间无效') from e
    if t>now+timedelta(seconds=60):raise QuotaError('核实时间不能在未来')
    return t
def validate(raw,now=None):
    now=now or now_beijing()
    if not isinstance(raw,dict) or set(raw)!=FIELDS or raw['confirmed'] is not True:
        raise QuotaError('仅接收您从控制台核实并确认的数据')
    when=check_time(raw['checked_at'],now)
    limit=exact(raw['limit_cu'],'当月额度')
    used=exact(raw['used_cu'],'已计用量')
    rate=exact(raw['rate_cu_per_hour'],'CU/小时',optional=True)
    if rate is not None and Decimal(rate)<=0:raise QuotaError('每小时CU数须大于0；不清楚时留空')
    return {'checked_at':when.isoformat(timespec='seconds'),'period':when.strftime('%Y-%m'),
            'limit_cu':limit,'used_cu':used,'rate_cu_per_hour':rate}
def path(work):
    w=Path(work).resolve(strict=True)
    p=w/'studio-gpu-quota.json'
    if p.is_symlink() or (p.exists() and p.resolve(strict=True)!=p):raise QuotaError('本机额度记录路径无效')
    return p
def _read(work,now):
    p=path(work)
    if not p.exists():return None
    if not p.is_file() or p.stat().st_size>4096:raise QuotaError('记录无效')
    d=json.loads(p.read_text('utf-8'))
    if not isinstance(d,dict) or set(d)!={'schema','record'} or type(d['schema']) is not int or d['schema']!=1:raise QuotaError('记录格式无效')
    rec=d['record']
    if not isinstance(rec,dict) or set(rec)!=(FIELDS-{'confirmed'}|{'period'}):raise QuotaError('快照字段无效')
    raw={k:rec[k] for k in FIELDS-{'confirmed'}}|{'confirmed':True}
    expected=validate(raw,now)
    if expected!=rec:raise QuotaError('快照内容无效')
    return expected
API_SOURCE='阿里云账单 API · DSW月度资源包'
PROVIDER_FRESH_SECONDS=3600
def provider_path(work):
    w=Path(work).resolve(strict=True);p=w/'studio-gpu-quota-provider.json'
    if p.is_symlink() or (p.exists() and p.resolve(strict=True)!=p):raise QuotaError('同步记录路径无效')
    return p
def _provider_validate(rec,now):
    fields=(FIELDS-{'confirmed'}|{'period','valid_until'})
    if not isinstance(rec,dict) or set(rec)!=fields:raise QuotaError('同步记录字段无效')
    raw={k:rec[k] for k in FIELDS-{'confirmed'}}|{'confirmed':True}
    expected=validate(raw,now)
    if {k:v for k,v in rec.items() if k!='valid_until'}!=expected:raise QuotaError('同步记录内容无效')
    expiry=rec['valid_until']
    if not isinstance(expiry,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00',expiry):
        raise QuotaError('同步记录有效期无效')
    if datetime.fromisoformat(expiry)<=datetime.fromisoformat(rec['checked_at']):raise QuotaError('同步记录有效期已结束')
    return rec
def _provider_read(work,now):
    p=provider_path(work)
    if not p.exists():return None
    if not p.is_file() or p.stat().st_size>4096:raise QuotaError('同步记录无效')
    rec=json.loads(p.read_text('utf-8'))
    return _provider_validate(rec,now)
def save_provider_snapshot(work,rec,now=None):
    """Called only by the separately configured read-only operator process."""
    now=now or now_beijing();rec=_provider_validate(rec,now)
    with LOCK:
        old=_provider_read(work,now)
        if old and datetime.fromisoformat(rec['checked_at'])<datetime.fromisoformat(old['checked_at']):
            raise QuotaError('新读取时间不能早于现有同步记录')
        p=provider_path(work);tmp=p.with_name('.provider-quota-'+uuid.uuid4().hex+'.part')
        try:
            with tmp.open('x',encoding='utf-8') as f:
                os.chmod(tmp,0o600)
                json.dump(rec,f,ensure_ascii=False,sort_keys=True);f.flush();os.fsync(f.fileno())
            os.replace(tmp,p)
        finally:tmp.unlink(missing_ok=True)
    return snapshot_status(work,now)
def snapshot_status(work,now=None):
    now=now or now_beijing()
    status={'connection':'not_connected','live_balance_known':False,'source':SOURCE,'device':DEVICE,
            'as_of_now':now.isoformat(timespec='seconds'),'active_period':now.strftime('%Y-%m'),
            'snapshot':None,'remaining_cu':None,'estimated_minutes':None,'is_current_month':False,
            'accounted_over_limit':False,'note':'未接通云端。实际余额无法查询；月度用量可能延迟。'}
    with LOCK:
        try:rec=_read(work,now)
        except (OSError,QuotaError,ValueError,TypeError,KeyError):
            status['note']='本机记录无法核验；实际余额未知。请保留原记录并检查。'
            return status
    try:provider=_provider_read(work,now)
    except (OSError,QuotaError,ValueError,TypeError,KeyError):provider=None
    if provider is not None and (rec is None or provider['checked_at']>=rec['checked_at']):
        valid=now<datetime.fromisoformat(provider['valid_until'])
        fresh=valid and (now-datetime.fromisoformat(provider['checked_at'])).total_seconds()<=PROVIDER_FRESH_SECONDS and provider['period']==status['active_period']
        rec={k:v for k,v in provider.items() if k!='valid_until'}
        status['source']=API_SOURCE
        status['connection']='api_synced' if fresh else 'api_stale'
        # Provider accounts can lag; a recently queried ledger is not a guarantee of real-time usage.
        status['note']='已自动读取阿里云账面额度；计量可能延迟，预计时间仅供参考。' if fresh else '上次API数据已过期或超时；当前余额未核实。'
    if rec is None:return status
    status['snapshot']=rec
    total,used=Decimal(rec['limit_cu']),Decimal(rec['used_cu'])
    remaining=max(Decimal('0'),total-used)
    status['remaining_cu']=format(remaining.normalize(),'f') if remaining else '0'
    status['accounted_over_limit']=used>total
    status['is_current_month']=rec['period']==status['active_period']
    if status['is_current_month'] and status['connection']!='api_stale' and rec['rate_cu_per_hour'] is not None:
        status['estimated_minutes']=int((remaining*60/Decimal(rec['rate_cu_per_hour'])).to_integral_value(rounding=ROUND_FLOOR))
    if not status['is_current_month']:status['note']='这是历史月份的控制台记录；当前月份实际额度未知。'
    return status
def save_verified_snapshot(work,raw,now=None):
    now=now or now_beijing();rec=validate(raw,now)
    with LOCK:
        old=_read(work,now)
        if old and datetime.fromisoformat(rec['checked_at'])<datetime.fromisoformat(old['checked_at']):
            raise QuotaError('新核实时间不能早于现有记录')
        p=path(work);tmp=p.with_name('.quota-'+uuid.uuid4().hex+'.part')
        try:
            with tmp.open('x',encoding='utf-8') as f:
                json.dump({'schema':1,'record':rec},f,ensure_ascii=False,sort_keys=True);f.flush();os.fsync(f.fileno())
            os.replace(tmp,p)
        finally:tmp.unlink(missing_ok=True)
        return snapshot_status(work,now)
