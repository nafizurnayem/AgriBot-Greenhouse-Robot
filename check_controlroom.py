"""Web integration using a temporary DB and real model with a mocked camera frame."""
import io
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from PIL import Image


def main():
    with tempfile.TemporaryDirectory() as temp:
        os.environ['GREENHOUSE_DB_PATH']=str(Path(temp)/'web.sqlite3')
        os.environ['CAPTURE_IMAGE_DIR']=str(Path(temp)/'captures')
        os.environ['AGRIBOT_DISABLE_GPIO']='1'  # never claim GPIO while the real service may be running
        import web_app as web
        client=web.app.test_client()
        app_page=client.get('/')
        assert app_page.status_code==200 and b'/static/app/app.js' in app_page.data and b'id="estop"' in app_page.data
        assert client.get('/static/app/app.js').status_code==200 and client.get('/static/app/app.css').status_code==200
        assert client.get('/api/robot/status').get_json()['patrol']['max_stations']>=1
        for page in ('/classic','/dashboard','/camera','/upload','/history'):  # removed old pages send bookmarks to the app
            response=client.get(page)
            assert response.status_code==301 and response.headers['Location'].endswith('/'),page
        for gone in ('/legacy/camera','/legacy/dashboard','/static/operator.js','/static/dashboard_chat.js'):
            assert client.get(gone).status_code==404,gone
        assert client.post('/camera/analyze').status_code in (404,405) and client.post('/agribot/request').status_code in (404,405)
        with patch.object(web.camera_worker,'latest_image',side_effect=RuntimeError('No fresh frame')):
            assert client.post('/api/camera/capture',json={}).status_code==503
        image=Image.open(web.PACKAGE_ROOT/'test_samples/05_tomato_early_blight.jpg').convert('RGB')
        with patch.object(web.camera_worker,'latest_image',return_value=image):
            result=client.post('/api/camera/capture',json={'sample_id':'=1+1'})
        assert result.status_code==200,result.data
        result=result.get_json();iid=result['inspection_id']
        assert result['workflow']['disease_detected']
        assert result['preview'].startswith('data:image/jpeg;base64,')
        row=client.get('/api/inspections/'+iid).get_json()
        assert row['workflow']['prediction'] and row['image_url']==result['image_url']=='/captures/'+iid+'.jpg'
        photo=client.get(row['image_url'])
        assert photo.status_code==200 and photo.mimetype=='image/jpeg' and Image.open(io.BytesIO(photo.data)).size==image.size
        assert client.get('/captures/not-an-id.jpg').status_code==404
        printable=client.get('/report/'+iid)
        assert printable.status_code==200 and b'Leaf Inspection Report' in printable.data and ('/#/leaf/'+iid).encode() in printable.data
        assert client.get('/report/not-found').status_code==404
        farmer=client.get('/farmer')
        assert farmer.status_code==200 and row['image_url'].encode() in farmer.data and b'Possible disease' in farmer.data
        assert b'/static/app/farmer.css' in farmer.data and client.get('/static/app/farmer.css').status_code==200
        assert b'lang="en"' in farmer.data and b'agribot_lang' not in (farmer.headers.get('Set-Cookie') or '').encode()
        bangla=client.get('/farmer?lang=bn')  # choosing Bangla is remembered for the app and the report
        assert bangla.status_code==200 and 'agribot_lang=bn' in bangla.headers.get('Set-Cookie','')
        assert 'রোগের সম্ভাবনা'.encode() in bangla.data and b'lang="bn"' in bangla.data and b'href="/farmer?lang=en"' in bangla.data
        assert 'টমেটো — আগাম ধসা'.encode() in bangla.data and b'Tomato \xe2\x80\x94 Early blight' not in bangla.data  # model names in Bangla too
        from greenhouse_classifier import display_name
        i18n=client.get('/static/app/i18n.js').data.decode()
        for cls in (web.PACKAGE_ROOT/'classes.txt').read_text().split():
            name=display_name(cls)
            assert web.DISPLAY_NAMES_BN.get(name) and ("'"+name+"': '"+web.DISPLAY_NAMES_BN[name]+"'") in i18n, name
        assert 'রোগের সম্ভাবনা'.encode() in client.get('/farmer').data  # cookie kept by the test client
        assert b'Possible disease' in client.get('/farmer?lang=en').data
        client.delete_cookie('agribot_lang')
        assert b'lang="bn"' in client.get('/farmer',headers={'Accept-Language':'bn-BD,bn;q=0.9'}).data
        assert client.get('/static/app/i18n.js').status_code==200 and b'id="lang-btn"' in client.get('/').data
        for show in ('disease','healthy','review','bogus'): assert client.get('/farmer?show='+show).status_code==200
        manifest=client.get('/manifest.webmanifest')
        assert manifest.status_code==200 and manifest.get_json(force=True)['start_url']=='/'
        assert client.get('/static/icon-192.png').status_code==200
        assert client.get('/api/history').get_json()['summary']['accepted']==1
        assert "'=1+1" in client.get('/history.csv').data.decode()
        chat=client.post('/api/chat',json={'inspection_id':iid,'message':'ki oshudh dibo','language':'bn-Latn'})
        assert chat.status_code==200 and len(chat.get_json()['rag']['sources'])==1
        headers={'X-Greenhouse-Control':'1'}
        payload={'action':'forward','client_id':'test-client','sequence':1}
        assert client.post('/api/robot/command',json=payload).status_code==403
        assert client.post('/api/robot/command',json=payload,headers={**headers,'Origin':'http://other-host'}).status_code==403
        assert client.post('/api/robot/command',json=payload,headers=headers).status_code==409
        assert client.post('/api/robot/tour/start',json={'client_id':'test-client'},headers=headers).status_code==409
        payload.update(action='emergency_stop',sequence=2)
        assert client.post('/api/robot/command',json=payload,headers=headers).get_json()['emergency_stopped']
        assert client.get('/api/missions/not-found').status_code==404
        assert client.get('/missions/not-found').status_code==404
        mid=web.store.create_mission()
        web.store.record(source='test',sample_id='test',image_sha256='test',workflow=result['workflow'],expert_label=None,
                         model_sha256=web.classifier.model_sha256,runtime=web.classifier.runtime_name,mission_id=mid,station_index=1)
        web.store.finish_mission(mid,'stopped','Test only')
        assert client.get('/missions/'+mid).status_code==200
        assert client.get('/api/missions/'+mid).get_json()['counts']['disease']==1
        assert 'station_index' in client.get('/api/missions/'+mid+'/csv').data.decode()
        # Concurrent callers must not overwrite the shared interpreter input tensor.
        samples=sorted((web.PACKAGE_ROOT/'test_samples').glob('*.jpg'))
        inputs=[Image.open(p).convert('RGB') for p in samples]
        with ThreadPoolExecutor(max_workers=4) as pool:
            outputs=list(pool.map(web.classifier.predict,inputs*2))
        assert [p.class_name for p in outputs]==web.classifier.classes*2
        web.robot.close();web.camera_worker.stop();web.sensor_monitor.stop()
        # deleting one report removes the row and its photo; the app header is required
        import sqlite3
        from datetime import datetime, timedelta, timezone
        ctl={'X-Greenhouse-Control':'1'}
        photo_path=web.CAPTURE_DIR/web.store.get(iid)['image_path']
        assert photo_path.is_file()
        assert client.post(f'/api/inspections/{iid}/delete',json={}).status_code==403
        assert client.post(f'/api/inspections/{iid}/delete',json={},headers={**ctl,'Origin':'http://evil.example'}).status_code==403
        assert client.post(f'/api/inspections/{iid}/delete',json={},headers=ctl).get_json()['deleted']==iid
        assert web.store.get(iid) is None and not photo_path.exists() and client.get(f'/captures/{iid}.jpg').status_code==404
        assert client.post(f'/api/inspections/{iid}/delete',json={},headers=ctl).status_code==404
        # auto delete: off by default, 1-3650 days, deletes only reports older than the period
        assert client.get('/api/retention').get_json()['days']==0
        with patch.object(web.camera_worker,'latest_image',return_value=image):
            remaining=[client.post('/api/camera/capture',json={}).get_json()['inspection_id'] for _ in range(2)]
        old_photo=web.CAPTURE_DIR/web.store.get(remaining[0])['image_path']
        old=(datetime.now(timezone.utc)-timedelta(days=40)).isoformat(timespec='seconds')
        with sqlite3.connect(web.store.path) as db: db.execute('UPDATE inspections SET created_at_utc=? WHERE id=?',(old,remaining[0]))
        for bad in ({'days':'x'},{'days':-1},{'days':9999},{}):
            assert client.post('/api/retention',json=bad,headers=ctl).status_code==400,bad
        assert client.post('/api/retention',json={'days':30}).status_code==403
        assert client.get('/api/retention?preview=30').get_json()['would_delete']==1
        saved=client.post('/api/retention',json={'days':30},headers=ctl).get_json()
        assert saved['days']==30 and saved['deleted_now']==1 and web.store.get(remaining[0]) is None and web.store.get(remaining[1]) and not old_photo.exists()
        assert web.retention_days()==30 and web.run_retention()==0
        assert client.post('/api/retention',json={'days':12},headers=ctl).get_json()['days']==12
        assert client.post('/api/retention',json={'days':0},headers=ctl).get_json()['days']==0 and web.retention_days()==0
        with sqlite3.connect(web.store.path) as db:
            actions=[r[0] for r in db.execute('SELECT action FROM agribot_events')]
        assert {'delete_inspection','auto_delete','auto_delete_setting'}<=set(actions)
        js=client.get('/static/app/app.js').data
        assert b'/api/retention' in js and b"'Delete report'" in js
        assert client.get('/static/app/motion.js').status_code==200 and b'motion.js' in client.get('/').data and b'motion.js' in client.get('/farmer').data
        assert b'enterAnimation' in js and b'prefers-reduced-motion' in client.get('/static/app/app.css').data
    print('PASS: unified page, stale/captured camera paths, real leaf model, saved RAG chat, CSV safety, disabled motor gates, cross-origin control rejection, mission reports, concurrent inference, report delete and auto delete')
if __name__=='__main__':main()
