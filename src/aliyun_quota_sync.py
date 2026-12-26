"""One-shot read-only BSS quota connector; disabled until the operator supplies
a dedicated, least-privilege credential. No GPU start/stop/renew/purchase API.
Do not import a primary-account credential or share raw responses.
"""
import argparse, os, sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import gpu_quota as quota

EXPECTED_COMMODITY = "learn_dswfreetier_dp_cn"
EXPECTED_UNIT = "calculation"
ENDPOINT = "business.aliyuncs.com"

def _utc(value):
    if not isinstance(value,str) or not value.endswith('Z'):
        raise ValueError('Provider validity timestamp missing')
    return datetime.fromisoformat(value[:-1]+'+00:00')

def snapshot_from_result(body, package_id, rate, now=None):
    """Allow one exact, currently valid monthly DSW free package only."""
    now=now or quota.now_beijing()
    if not isinstance(package_id,str) or not package_id.startswith(EXPECTED_COMMODITY+'-'):
        raise ValueError('Explicit DSW free-package instance ID is required')
    if not isinstance(body,dict) or body.get('Success') is not True or body.get('Code')!='Success':
        raise ValueError('Billing provider did not confirm success')
    data=body['Data']
    if not isinstance(data,dict):raise ValueError('Invalid provider result')
    rows=data['Instances']['Instance']
    if not isinstance(rows,list) or not rows:raise ValueError('No matching resource packs')
    matches=[x for x in rows if isinstance(x,dict) and x.get('InstanceId')==package_id]
    if len(matches)!=1:raise ValueError('Expected exactly one configured package')
    row=matches[0]
    if (row.get('CommodityCode')!=EXPECTED_COMMODITY or row.get('Status')!='Available'
        or row.get('DeductType')!='PeriodMonth' or row.get('TotalAmountUnit')!=EXPECTED_UNIT
        or row.get('RemainingAmountUnit')!=EXPECTED_UNIT):
        raise ValueError('Not an available monthly DSW free trial package with CU units')
    valid_from,valid_to=_utc(row['EffectiveTime']),_utc(row['ExpiryTime'])
    if not valid_from<=now.astimezone(timezone.utc)<valid_to:
        raise ValueError('Provider package is not currently effective')
    total=quota.exact(row['TotalAmount'],'月度额度')
    remaining=quota.exact(row['RemainingAmount'],'剩余额度')
    if Decimal(remaining)>Decimal(total):raise ValueError('Inconsistent provider remaining amount')
    used=format(Decimal(total)-Decimal(remaining),'f')
    raw={'checked_at':now.astimezone(quota.TZ).isoformat(timespec='seconds'),'limit_cu':total,
         'used_cu':used,'rate_cu_per_hour':rate,'confirmed':True}
    return quota.validate(raw,now)|{'valid_until':valid_to.astimezone(quota.TZ).isoformat(timespec='seconds')}

def read_provider():
    """Uses only the explicitly named Studio credential, not default/profile discovery."""
    from alibabacloud_bssopenapi20171214.client import Client
    from alibabacloud_bssopenapi20171214 import models
    from alibabacloud_tea_openapi import models as openapi
    from alibabacloud_tea_util import models as util
    key=os.environ['STUDIO_ALI_READ_ACCESS_KEY_ID']
    secret=os.environ['STUDIO_ALI_READ_ACCESS_KEY_SECRET']
    if not key or not secret:raise ValueError('Read-only credential missing')
    config=openapi.Config(access_key_id=key,access_key_secret=secret,endpoint=ENDPOINT,protocol='HTTPS')
    token=os.environ.get('STUDIO_ALI_READ_SECURITY_TOKEN')
    if token:config.security_token=token
    request=models.QueryResourcePackageInstancesRequest(product_code='learn',page_num=1,page_size=300,include_partner=False)
    result=Client(config).query_resource_package_instances_with_options(request,util.RuntimeOptions(autoretry=False,connect_timeout=6000,read_timeout=10000))
    return result.body.to_map()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',required=True,type=Path)
    p.add_argument('--verify-only',action='store_true',help='Query and validate, do not save the snapshot')
    a=p.parse_args()
    try:
        row=snapshot_from_result(read_provider(),os.environ['STUDIO_ALI_DSW_PACKAGE_ID'],os.environ.get('STUDIO_ALI_DSW_RATE') or None)
        if not a.verify_only:quota.save_provider_snapshot(a.workspace,row)
        # No IDs, raw response, account metadata, credentials or stack traces in log.
        print('DSW billing query validated; '+('not saved (verification only)' if a.verify_only else 'snapshot saved'))
    except Exception:
        print('DSW billing synchronization failed; preserve previous snapshot and check the configuration/permissions.',file=sys.stderr)
        return 1
    return 0
if __name__=='__main__':sys.exit(main())
