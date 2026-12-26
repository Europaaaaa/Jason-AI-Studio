import sys,unittest,tempfile
from datetime import datetime,timedelta
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import gpu_quota as quota
from aliyun_quota_sync import snapshot_from_result
NOW=datetime(2030,3,10,12,0,tzinfo=quota.TZ)
ID='learn_dswfreetier_dp_cn-synthetic-only'
ROW={'InstanceId':ID,'Status':'Available','DeductType':'PeriodMonth',
     'CommodityCode':'learn_dswfreetier_dp_cn','RemainingAmountUnit':'calculation',
     'TotalAmountUnit':'calculation','TotalAmount':'120','RemainingAmount':'98.750',
     'EffectiveTime':'2030-03-01T00:00:00Z','ExpiryTime':'2030-05-01T00:00:00Z'}
BASE={'Success':True,'Code':'Success','Data':{'Instances':{'Instance':[ROW]}}}
class QuotaProvider(unittest.TestCase):
    def test_provider_math_and_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=snapshot_from_result(BASE,ID,'4',NOW)
            a=quota.save_provider_snapshot(tmp,r,NOW)
            self.assertEqual(a['remaining_cu'],'98.75')
            self.assertEqual(a['estimated_minutes'],1481)
            self.assertEqual(a['connection'],'api_synced')
            self.assertFalse(a['live_balance_known']) # real time usage is not guaranteed
            stale=quota.snapshot_status(tmp,NOW+timedelta(hours=2))
            self.assertEqual(stale['connection'],'api_stale')
            self.assertIsNone(stale['estimated_minutes'])
    def test_different_package_wrong_units_bad_time(self):
        for change in ({'InstanceId':'wrong'},{'RemainingAmountUnit':'GB'},
                       {'Status':'Expired'},{'RemainingAmount':'999'},
                       {'RemainingAmount':'NaN'},{'ExpiryTime':'2030-03-01T00:00:00Z'},
                       {'DeductType':'Absolute'},{'CommodityCode':'other'}):
            with self.subTest(change=change),self.assertRaises((ValueError,KeyError)):
                b=deepcopy(BASE);b['Data']['Instances']['Instance'][0].update(change)
                snapshot_from_result(b,ID,None,NOW)
    def test_wrong_or_ambiguous_response(self):
        with self.assertRaises(ValueError):snapshot_from_result(BASE,'other',None,NOW)
        b=deepcopy(BASE);b['Data']['Instances']['Instance'].append(ROW)
        with self.assertRaises(ValueError):snapshot_from_result(b,ID,None,NOW)
        b=deepcopy(BASE);b['Success']=False
        with self.assertRaises(ValueError):snapshot_from_result(b,ID,None,NOW)
    def test_manual_can_be_newer_without_claiming_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            quota.save_provider_snapshot(tmp,snapshot_from_result(BASE,ID,None,NOW),NOW)
            later=NOW+timedelta(minutes=10)
            raw={'checked_at':later.isoformat(timespec='seconds'),'confirmed':True,'limit_cu':'120','used_cu':'25','rate_cu_per_hour':'4'}
            a=quota.save_verified_snapshot(tmp,raw,later)
            self.assertEqual(a['connection'],'not_connected')
            self.assertEqual(a['remaining_cu'],'95')
    def test_month_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            quota.save_provider_snapshot(tmp,snapshot_from_result(BASE,ID,'4',NOW),NOW)
            new=datetime(2030,4,1,0,0,tzinfo=quota.TZ)
            a=quota.snapshot_status(tmp,new)
            self.assertEqual(a['connection'],'api_stale')
            self.assertFalse(a['is_current_month'])
            self.assertIsNone(a['estimated_minutes'])
if __name__=='__main__':unittest.main()
