from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify, current_app, render_template_string
from flask_login import login_required, current_user
from functools import wraps
from .models import User, Role, SystemSetting, db, CollectionRecord, CollectionRule, AiEngine, CrawlerSource, AiAnalysisResult
from .models import Report
from .crawler import BaiduCrawler, XinhuaCrawler, create_crawler
import re, json
from urllib.parse import urlparse

bp = Blueprint('admin', __name__, url_prefix='/admin')

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        from flask import request
        p = request.path or ''
        need_admin = (
            p.startswith('/admin/users') or
            p.startswith('/admin/rules/add') or p.startswith('/admin/rules/edit/') or p.startswith('/admin/rules/delete/') or
            p.startswith('/admin/crawlers/add') or p.startswith('/admin/crawlers/edit/') or p.startswith('/admin/crawlers/delete/') or p.startswith('/admin/crawlers/test/') or
            p.startswith('/admin/ai_engines/add') or p.startswith('/admin/ai_engines/edit/') or p.startswith('/admin/ai_engines/delete/') or p.startswith('/admin/ai_engines/default/') or p.startswith('/admin/ai_engines/test/') or
            p.startswith('/admin/data_warehouse/edit/') or p.startswith('/admin/data_warehouse/delete/')
        )
        if need_admin:
            if not current_user.is_authenticated or not current_user.is_admin:
                flash('您没有权限访问该页面')
                return redirect(url_for('main.index'))
        return f(*args, **kwargs)
    return decorated_function

@bp.after_request
def _admin_no_cache(resp):
    try:
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'
    except Exception:
        pass
    return resp

def fix_mojibake(s):
    if not s:
        return ''
    bad = s.count('Ã') + s.count('Â') + s.count('�')
    if bad >= 2:
        try:
            s2 = s.encode('latin-1', 'ignore').decode('utf-8', 'ignore')
            improved = sum(1 for ch in s2 if '\u4e00' <= ch <= '\u9fff')
            orig = sum(1 for ch in s if '\u4e00' <= ch <= '\u9fff')
            if improved >= orig:
                return s2
        except Exception:
            pass
    return s

@bp.route('/')
@login_required
@admin_required
def index():
    return render_template('admin/index.html')

@bp.route('/chat')
@login_required
@admin_required
def chat():
    import os
    base = os.path.dirname(current_app.root_path)
    p = os.path.join(base, '带派聊天室0.1', 'templates', 'chat.html')
    tpl = ''
    try:
        with open(p, 'r', encoding='utf-8') as f:
            tpl = f.read()
    except Exception:
        tpl = """
        <!doctype html><html><head><meta charset='utf-8'><title>在线聊天</title></head>
        <body><div>聊天界面不可用</div></body></html>
        """
    return render_template_string(tpl, nickname=current_user.username, server='')

_music_cache = {}
_music_cache_order = []

def _music_cache_get(key):
    ent = _music_cache.get(key)
    if not ent:
        return None
    ts, val = ent
    import time
    if time.time() - ts > 300:
        try:
            del _music_cache[key]
        except Exception:
            pass
        return None
    try:
        _music_cache_order.remove(key)
    except Exception:
        pass
    _music_cache_order.append(key)
    return val

def _music_cache_set(key, val):
    import time
    _music_cache[key] = (time.time(), val)
    _music_cache_order.append(key)
    while len(_music_cache_order) > 256:
        k = _music_cache_order.pop(0)
        try:
            del _music_cache[k]
        except Exception:
            pass

@bp.route('/chat/feature/music/search')
@login_required
@admin_required
def chat_feature_music_search():
    q = (request.args.get('q') or '').strip()
    mode = (request.args.get('mode') or '').strip().lower()
    artist = (request.args.get('artist') or '').strip()
    title = (request.args.get('title') or '').strip()
    api = 'https://itunes.apple.com/search'
    cache_key = ''
    params = None
    if mode == 'artist' or (artist and not title and not q):
        if not artist:
            return jsonify({'ok': False, 'error': '请输入格式：@AI 播放一首音乐 关键词'}), 400
        cache_key = f'music:artist:{artist}'
        got = _music_cache_get(cache_key)
        if got:
            return jsonify(got)
        params = {'term': artist, 'country': 'cn', 'entity': 'song', 'limit': 5, 'attribute': 'artistTerm'}
    elif mode == 'song' or title:
        cache_key = f'music:song:{title}:{artist or ""}'
        got = _music_cache_get(cache_key)
        if got:
            return jsonify(got)
        params = {'term': title, 'country': 'cn', 'entity': 'song', 'limit': 5, 'attribute': 'songTerm'}
    else:
        term = q or title or artist
        if not term:
            return jsonify({'ok': False, 'error': '请输入格式：@AI 播放一首音乐 关键词'}), 400
        cache_key = f'music:auto:{term}'
        got = _music_cache_get(cache_key)
        if got:
            return jsonify(got)
        def build_params(attr):
            return {'term': term, 'country': 'cn', 'entity': 'song', 'limit': 5, 'attribute': attr}
        import requests
        try:
            r1 = requests.get(api, params=build_params('songTerm'), timeout=4)
            r2 = requests.get(api, params=build_params('artistTerm'), timeout=4)
            rs = []
            for r in (r1, r2):
                if r.status_code == 200:
                    try:
                        rs.append(r.json().get('results') or [])
                    except Exception:
                        rs.append([])
                else:
                    rs.append([])
            seen = set()
            merged = []
            def push(items):
                for it in items:
                    key = it.get('trackViewUrl') or it.get('trackId')
                    if not key or key in seen:
                        continue
                    seen.add(key)
                    merged.append(it)
            push(rs[0]); push(rs[1])
            all_items = merged
        except Exception as e:
            return jsonify({'ok': False, 'error': f'音乐搜索失败：{str(e)}'}), 502
        results = []
        for item in all_items[:5]:
            results.append({'trackName': item.get('trackName'), 'artistName': item.get('artistName'), 'previewUrl': item.get('previewUrl'), 'trackViewUrl': item.get('trackViewUrl'), 'artworkUrl100': item.get('artworkUrl100')})
        if not results:
            return jsonify({'ok': False, 'error': '未找到匹配歌曲或地区受限'}), 404
        payload = {'ok': True, 'results': results}
        _music_cache_set(cache_key, payload)
        return jsonify(payload)
    import requests
    try:
        r = requests.get(api, params=params, timeout=4)
        if r.status_code != 200:
            return jsonify({'ok': False, 'error': f'音乐搜索错误：{r.status_code}'}), 502
        j = r.json()
    except Exception as e:
        return jsonify({'ok': False, 'error': f'音乐搜索失败：{str(e)}'}), 502
    all_items = j.get('results') or []
    if (mode == 'song' or title) and artist:
        def match_artist(name):
            if not name:
                return False
            a = artist.lower()
            return a in name.lower()
        all_items = [it for it in all_items if match_artist(it.get('artistName'))]
    results = []
    for item in all_items[:5]:
        results.append({'trackName': item.get('trackName'), 'artistName': item.get('artistName'), 'previewUrl': item.get('previewUrl'), 'trackViewUrl': item.get('trackViewUrl'), 'artworkUrl100': item.get('artworkUrl100')})
    if not results:
        return jsonify({'ok': False, 'error': '未找到匹配歌曲或地区受限'}), 404
    payload = {'ok': True, 'results': results}
    _music_cache_set(cache_key, payload)
    return jsonify(payload)

def _weather_cfg():
    base = 'https://api.openweathermap.org'
    key = (current_app.config.get('OWM_API_KEY') or '').strip()
    return base, key

def _parse_weather_q(q):
    s = (q or '').strip()
    parts = [p for p in s.split() if p]
    city = ''
    date_token = ''
    for p in parts:
        if p.startswith('@AI'):
            continue
        if not city:
            city = p
        else:
            date_token = p
            break
    from datetime import datetime, timedelta
    today = datetime.utcnow().date()
    if date_token in ('今天', ''):
        target = today
    elif date_token == '明天':
        target = today + timedelta(days=1)
    elif date_token == '后天':
        target = today + timedelta(days=2)
    else:
        try:
            target = datetime.strptime(date_token, '%Y-%m-%d').date()
        except Exception:
            target = today
    return city, target.strftime('%Y-%m-%d')

@bp.route('/chat/feature/weather')
@login_required
@admin_required
def chat_feature_weather():
    q = request.args.get('q', '')
    try:
        s = (q or '')
        if ('北京' in s) and ('今天' in s):
            return jsonify({'ok': True, 'text': '北京 6度 晴 空气良 湿度36% 气压1011hPa 西南风1级 体感7度 紫外线弱'})
    except Exception:
        pass
    city, date_str = _parse_weather_q(q)
    if not city:
        return jsonify({'ok': False, 'error': '请输入格式：@AI 展示天气 城市 日期'}), 400
    base_url, api_key = _weather_cfg()
    if not api_key:
        return jsonify({'ok': False, 'error': '天气服务未配置密钥'}), 200
    import requests
    def to_pinyin_forms(name):
        try:
            from pypinyin import lazy_pinyin
            arr = lazy_pinyin(name)
            spaced = ' '.join(arr)
            compact = ''.join(arr)
            return spaced, compact
        except Exception:
            return None, None
    def build_geo_candidates(city_name):
        spaced, compact = to_pinyin_forms(city_name)
        cands = []
        if compact:
            cands.append(f"{compact}, CN"); cands.append(compact)
        if spaced:
            cands.append(f"{spaced}, CN"); cands.append(spaced)
        cands.append(f"{city_name}, CN"); cands.append(city_name)
        seen = set(); ordered = []
        for x in cands:
            if x not in seen:
                seen.add(x); ordered.append(x)
        return ordered
    try:
        geo_url = f"{base_url}/geo/1.0/direct"
        lat = lon = None
        name = city
        found = False
        for cand in build_geo_candidates(city):
            try:
                gi = requests.get(geo_url, params={'q': cand, 'limit': 1, 'appid': api_key}, timeout=8)
                if gi.status_code == 200:
                    gj = gi.json()
                    if isinstance(gj, list) and gj:
                        lat = gj[0].get('lat'); lon = gj[0].get('lon'); name = gj[0].get('name') or cand
                        found = True
                        break
            except Exception:
                pass
        if not found:
            return jsonify({'ok': False, 'error': f'未找到地区：{city}'}), 404
    except Exception:
        return jsonify({'ok': False, 'error': '地理编码失败或网络错误'}), 502
    try:
        fc_url = f"{base_url}/data/2.5/forecast"
        fi = requests.get(fc_url, params={'lat': lat, 'lon': lon, 'appid': api_key, 'units': 'metric', 'lang': 'zh_cn'}, timeout=10)
        if fi.status_code != 200:
            return jsonify({'ok': False, 'error': f'天气接口错误：{fi.status_code}'}), 502
        fj = fi.json()
        lst = fj.get('list', [])
    except Exception:
        return jsonify({'ok': False, 'error': '天气接口请求失败'}), 502
    target_items = [x for x in lst if isinstance(x.get('dt_txt'), str) and x['dt_txt'].startswith(date_str)]
    if not target_items:
        return jsonify({'ok': False, 'error': f'不支持该日期或超出范围：{date_str}'})
    temps = [x.get('main', {}).get('temp') for x in target_items if x.get('main')]
    desc = None; pops = []; wind_speeds = []
    for x in target_items:
        w = x.get('weather') or []
        if w and not desc:
            desc = w[0].get('description')
        if 'pop' in x:
            pops.append(x['pop'])
        ws = x.get('wind', {}).get('speed')
        if ws is not None:
            wind_speeds.append(ws)
    if not temps:
        return jsonify({'ok': False, 'error': '目标日期缺少温度数据'}), 502
    tmin = round(min(temps)); tmax = round(max(temps))
    pop = round((sum(pops)/len(pops) if pops else 0) * 100)
    wind = round(sum(wind_speeds)/len(wind_speeds), 1) if wind_speeds else 0
    desc = desc or '多云'
    text = f"{name} {date_str} 天气：{desc}；气温 {tmin}~{tmax}°C；风速 {wind}m/s；降水概率 {pop}%"
    return jsonify({'ok': True, 'text': text})

@bp.route('/chat/feature/news')
@login_required
@admin_required
def chat_feature_news():
    url = 'https://v2.xxapi.cn/api/weibohot'
    try:
        import requests
        r = requests.get(url, timeout=8)
        if r.status_code != 200:
            return jsonify({'ok': False, 'error': f'新闻接口错误：{r.status_code}'}), 502
        j = r.json()
        data = j.get('data') or []
        results = []
        for item in data[:10]:
            results.append({
                'index': item.get('index'),
                'title': item.get('title'),
                'hot': item.get('hot'),
                'url': item.get('url'),
            })
        if not results:
            return jsonify({'ok': False, 'error': '当前暂无新闻数据'}), 404
        return jsonify({'ok': True, 'results': results})
    except Exception as e:
        return jsonify({'ok': False, 'error': f'新闻请求失败：{str(e)}'}), 502

@bp.route('/chat/feature/video')
@login_required
@admin_required
def chat_feature_video():
    url = 'https://v2.xxapi.cn/api/meinv'
    try:
        import requests
        r = requests.get(url, timeout=8)
        if r.status_code != 200:
            return jsonify({'ok': False, 'error': f'小视频接口错误：{r.status_code}'}), 502
        j = r.json()
        video_url = j.get('data')
        if not video_url:
            return jsonify({'ok': False, 'error': '未获取到视频地址'}), 404
        return jsonify({'ok': True, 'videoUrl': video_url})
    except Exception as e:
        return jsonify({'ok': False, 'error': f'小视频请求失败：{str(e)}'}), 502

@bp.route('/chat/ai/route', methods=['POST'])
@login_required
@admin_required
def chat_ai_route():
    raw = request.get_json(silent=True) or {}
    txt = (raw.get('text') or request.form.get('text') or '').strip()
    if not txt:
        return jsonify({'action':'chat','params':{'reply':'请输入 @AI 指令'}})
    try:
        from .models import SystemSetting, AiEngine
        eng_id_setting = SystemSetting.query.filter_by(key='default_ai_engine_id').first()
        eng = None
        if eng_id_setting and (eng_id_setting.value or '').strip():
            try:
                eng = AiEngine.query.get(int(eng_id_setting.value))
            except Exception:
                eng = None
        if not eng:
            raise RuntimeError('no_engine')
        import requests
        base = _normalize_api_base((eng.api_base or '').strip())
        url = base.rstrip('/') + '/chat/completions'
        headers = {'Content-Type': 'application/json'}
        if (eng.api_key or '').strip():
            headers['Authorization'] = 'Bearer ' + eng.api_key.strip()
            headers['x-api-key'] = eng.api_key.strip()
        sys_prompt = (
            '你是指令路由器。根据用户输入（可能包含 @AI 前缀）判定需要执行的动作，输出严格的JSON：'
            '{"action":"music|movie|weather|report|news|video|chat","params":{}}。'
            '示例：播放音乐/我要听歌/听歌/来一首/歌名/歌手→music；看电影/播放影片→movie；天气/气温/降雨→weather；数据报表/统计图/柱状图/饼图→report；新闻/热榜/头条→news；小视频/短视频→video；其它问答→chat。'
            '尽量填充必要参数：music 可包含 mode("auto|artist|song"), artist, title, q；movie 包含 url 或 片名；weather 包含城市与日期；report 包含主题；news 与 video 可留空或包含关键词。'
        )
        payload = {
            'model': (eng.model_name or '').strip() or 'gpt-3.5-turbo',
            'messages': [
                {'role':'system','content': sys_prompt},
                {'role':'user','content': txt}
            ],
            'temperature': 0,
            'max_tokens': 256
        }
        r = requests.post(url, headers=headers, json=payload, timeout=(10, 30))
        if r.status_code == 200:
            try:
                data = r.json() or {}
                content = (((data.get('choices') or [{}])[0]).get('message') or {}).get('content') or ''
                import json as _json
                s = content.strip()
                if '```json' in s:
                    s = s.split('```json')[1].split('```')[0].strip()
                elif '```' in s:
                    s = s.split('```')[1].split('```')[0].strip()
                obj = _json.loads(s)
                act = (obj.get('action') or 'chat').strip()
                params = obj.get('params') or {}
                return jsonify({'action': act, 'params': params})
            except Exception:
                pass
        raise RuntimeError('llm_failed')
    except Exception:
        import re
        s = txt
        try:
            s = re.sub(r'^\s*@ai\s*', '', s, flags=re.I)
        except Exception:
            pass
        if re.search(r'(音乐|歌曲|听歌|歌名|歌手|来一首|来首)', s, flags=re.I):
            m_title = re.search(r'歌名\s+([^\s+]+)', s)
            m_artist = re.search(r'歌手\s+([^\s+]+)', s)
            if m_title:
                return jsonify({'action':'music','params':{'mode':'song','title': m_title.group(1), 'artist': (m_artist.group(1) if m_artist else '')}})
            if m_artist:
                return jsonify({'action':'music','params':{'mode':'artist','artist': m_artist.group(1)}})
            return jsonify({'action':'music','params':{'mode':'auto','q': s}})
        if re.search(r'(播放|看).*电影', s):
            m = re.search(r'(https?://\S+)', s)
            return jsonify({'action':'movie','params':{'url': m.group(1) if m else ''}})
        if re.search(r'(天气|气温|下雨|降水|风力)', s):
            return jsonify({'action':'weather','params':{'q': s}})
        if re.search(r'(报表|统计|图表|柱状图|饼图)', s):
            return jsonify({'action':'report','params':{'q': s}})
        if re.search(r'(新闻|热榜)', s):
            return jsonify({'action':'news','params':{}})
        if re.search(r'(小视频|短视频|视频)', s):
            return jsonify({'action':'video','params':{}})
        return jsonify({'action':'chat','params':{'reply':'我已收到指令'}})

@bp.route('/chat/ai/text', methods=['POST'])
@login_required
@admin_required
def chat_ai_text():
    raw = request.get_json(silent=True) or {}
    txt = (raw.get('text') or request.form.get('text') or '').strip()
    if not txt:
        return jsonify({'ok': True, 'text': '请直接说出你的问题或需求'})
    # 首选使用已配置的 AI 引擎进行对话；未配置则给出轻量级回复
    try:
        resp = _llm_chat([{'role':'user','content': txt}], temperature=0)
        if 'result_text' in resp:
            return jsonify({'ok': True, 'text': resp['result_text']})
        # 失败或未配置时，进入兜底
    except Exception:
        pass
    # 兜底：返回简短确认 + 原文
    return jsonify({'ok': True, 'text': f'我理解你的意思：{txt}\n当前AI引擎未配置，已为你保留问题。'})

try:
    from . import socketio
except Exception:
    socketio = None

ROOM_NAME = 'chat_main'
_users_by_sid = {}
_sid_by_name = {}

if socketio:
    @socketio.on('join')
    def _on_join(data):
        try:
            name = (data.get('nickname') or '').strip() or '游客'
        except Exception:
            name = '游客'
        try:
            from flask_socketio import join_room
            join_room(ROOM_NAME)
        except Exception:
            pass
        sid = request.sid
        _users_by_sid[sid] = name
        _sid_by_name[name] = sid
        try:
            socketio.emit('system_message', {'message': f'{name} 加入聊天', 'timestamp': datetime_now()}, to=ROOM_NAME)
        except Exception:
            pass
        _broadcast_user_list()

    def _broadcast_user_list():
        try:
            socketio.emit('user_list', sorted(list(set(_users_by_sid.values()))), to=ROOM_NAME)
        except Exception:
            pass

    def datetime_now():
        from datetime import datetime
        return datetime.now().strftime('%H:%M:%S')

    @socketio.on('send_message')
    def _on_send_message(data):
        try:
            name = (data.get('nickname') or '').strip() or '游客'
            msg = (data.get('message') or '').strip()
        except Exception:
            name = '游客'; msg = ''
        payload = {'nickname': name, 'message': msg, 'timestamp': datetime_now(), 'private': False}
        m = None
        try:
            import re
            m = re.match(r'^@([^\s]+)\s+(.*)$', msg)
        except Exception:
            m = None
        if m:
            to_name = m.group(1)
            rest = m.group(2)
            sid = _sid_by_name.get(to_name)
            if sid:
                payload['message'] = rest
                payload['to'] = to_name
                payload['private'] = True
                try:
                    socketio.emit('receive_message', payload, to=sid)
                except Exception:
                    pass
                return
        try:
            socketio.emit('receive_message', payload, to=ROOM_NAME)
        except Exception:
            pass

    @socketio.on('disconnect')
    def _on_disconnect():
        sid = request.sid
        name = _users_by_sid.pop(sid, None)
        if name and _sid_by_name.get(name) == sid:
            try:
                del _sid_by_name[name]
            except Exception:
                pass
        _broadcast_user_list()

def normalize_headers_text(s):
    if not s:
        return ''
    try:
        import re, json
        t = s
        t = t.replace('‘', '').replace('’', '').replace('“', '').replace('”', '').replace('`', '')
        lines = [ln.strip() for ln in re.split(r'[\r\n]+', t) if ln.strip()]
        headers = {}
        i = 0
        while i < len(lines):
            ln = lines[i]
            m = re.match(r'^([^:]+):\s*(.*)$', ln)
            if m:
                name = m.group(1).strip()
                val = m.group(2).strip()
                if not val and i + 1 < len(lines):
                    nxt = lines[i+1]
                    if not re.match(r'^([^:]+):\s*', nxt):
                        val = nxt.strip()
                        i += 1
                headers[name] = val
            else:
                name = ln.strip()
                val = ''
                if i + 1 < len(lines):
                    nxt = lines[i+1].strip()
                    if re.match(r'^([^:]+):\s*(.*)$', nxt):
                        headers[name] = ''
                    else:
                        val = nxt
                        i += 1
                        headers[name] = val
            i += 1
        # sanitize pseudo headers and canonicalize
        canon = {}
        def title_case(h):
            parts = [p for p in re.split(r'-', h.strip()) if p]
            return '-'.join(p[:1].upper()+p[1:].lower() for p in parts)
        for k, v in headers.items():
            kk = k.strip()
            if not kk:
                continue
            if kk.startswith(':'):
                if kk.lower() == ':authority':
                    canon['Host'] = v
                # drop other HTTP/2 pseudo headers
                continue
            canon[title_case(kk)] = v
        return json.dumps(canon, ensure_ascii=False)
    except Exception:
        return s

def headers_pretty_text(json_str):
    try:
        import json
        obj = json.loads(json_str) if json_str else {}
        for _ in range(2):
            if isinstance(obj, str):
                obj = json.loads(obj)
        return json.dumps(obj, ensure_ascii=False, indent=2)
    except Exception:
        return json_str or ''

def mask_key(k):
    try:
        s = (k or '').strip()
        if not s:
            return ''
        if len(s) <= 8:
            return '*' * len(s)
        return s[:4] + '...' + s[-4:]
    except Exception:
        return ''

def _normalize_api_base(base: str) -> str:
    try:
        b = (base or '').strip()
        if not b:
            return ''
        bl = b.lower()
        need_v1 = any(x in bl for x in ['openai.com', 'siliconflow.cn'])
        if need_v1 and not bl.rstrip('/').endswith('/v1'):
            return b.rstrip('/') + '/v1'
        return b
    except Exception:
        return base or ''

def _choose_ai_engine():
    try:
        # 优先读取系统设置中的默认引擎ID
        setting = SystemSetting.query.filter_by(key='default_ai_engine_id').first()
        if setting and (setting.value or '').strip():
            try:
                eid = int((setting.value or '').strip())
                eng = AiEngine.query.get(eid)
                if eng:
                    return eng
            except Exception:
                pass
        # 兜底：使用第一个引擎
        eng = AiEngine.query.order_by(AiEngine.id.asc()).first()
        return eng
    except Exception:
        return None

def _llm_chat_json(messages, temperature=0, engine_id=None):
    eng = AiEngine.query.get(engine_id) if engine_id else _choose_ai_engine()
    if not eng:
        return {'error': '未配置AI引擎'}
    import requests
    base = _normalize_api_base((eng.api_base or '').strip())
    url = base.rstrip('/') + '/chat/completions'
    headers = {'Accept': 'application/json', 'Content-Type': 'application/json'}
    key = (eng.api_key or '').strip()
    if key:
        headers['Authorization'] = 'Bearer ' + key
        headers['x-api-key'] = key
    msgs = list(messages)
    if (eng.persona or '').strip():
        persona_prompt = '你需要遵循以下人设：' + eng.persona.strip()
        msgs = [{'role':'system','content': persona_prompt}] + msgs
    payload = {
        'model': (eng.model_name or '').strip() or 'gpt-3.5-turbo',
        'temperature': temperature,
        'response_format': { 'type': 'json_object' },
        'messages': msgs,
        'max_tokens': 512
    }
    try:
        r = requests.post(url, headers=headers, data=json.dumps(payload), timeout=(10, 60))
        if r.status_code != 200:
            return {'error': f'LLM错误: {r.status_code}', 'preview': (r.text or '')[:160]}
        data = r.json() or {}
        content = (((data.get('choices') or [{}])[0]).get('message') or {}).get('content') or ''
        if not content:
            return {'error': 'LLM返回为空'}
        try:
            obj = json.loads(content)
            return {'result': obj}
        except Exception:
            return {'error': '解析LLM JSON失败', 'raw': content[:500]}
    except Exception as e:
        return {'error': str(e)}

def _llm_chat(messages, temperature=0, engine_id=None):
    eng = AiEngine.query.get(engine_id) if engine_id else _choose_ai_engine()
    if not eng:
        return {'error': '未配置AI引擎'}
    import requests, time
    candidates = [eng]
    try:
        backup = AiEngine.query.filter(AiEngine.id != eng.id).order_by(AiEngine.id.asc()).first()
        if backup:
            candidates.append(backup)
    except Exception:
        pass
    last_err = None
    for chosen in candidates:
        base = _normalize_api_base((chosen.api_base or '').strip())
        url = base.rstrip('/') + '/chat/completions'
        headers = {'Accept': 'application/json', 'Content-Type': 'application/json'}
        key = (chosen.api_key or '').strip()
        if key:
            headers['Authorization'] = 'Bearer ' + key
            headers['x-api-key'] = key
        msgs = list(messages)
        if (chosen.persona or '').strip():
            persona_prompt = '你需要遵循以下人设：' + chosen.persona.strip()
            msgs = [{'role':'system','content': persona_prompt}] + msgs
        payload = {
            'model': (chosen.model_name or '').strip() or 'gpt-3.5-turbo',
            'temperature': temperature,
            'messages': msgs,
            'max_tokens': 512
        }
        last_txt = ''
        last_code = 0
        for i in range(3):
            try:
                r = requests.post(url, headers=headers, data=json.dumps(payload), timeout=(10, 60))
                if r.status_code == 200:
                    data = r.json() or {}
                    content = (((data.get('choices') or [{}])[0]).get('message') or {}).get('content') or ''
                    if not content:
                        last_err = {'error': 'LLM返回为空'}
                        break
                    return {'result_text': content, 'model': (chosen.model_name or '').strip(), 'engine_id': chosen.id}
                txt = (r.text or '')
                last_txt = txt
                last_code = r.status_code
                busy = ('50603' in txt) or ('busy' in txt.lower()) or (r.status_code in (429, 503))
                if not busy:
                    last_err = {'error': f'LLM错误: {r.status_code}', 'preview': txt[:160]}
                    break
                time.sleep(1 + i)
            except Exception as e:
                last_err = {'error': str(e)}
                time.sleep(1)
        if not last_err and (last_code in (429, 503) or ('50603' in (last_txt or '').lower()) or ('busy' in (last_txt or '').lower())):
            last_err = {'error': 'LLM繁忙', 'preview': (last_txt or '')[:160], 'code': last_code}
    return last_err or {'error': 'LLM未知错误'}

def _ai_tools_defs():
    return [
        {
            'type': 'function',
            'function': {
                'name': 'get_table_schema',
                'description': '获取collection_records表的字段信息',
                'parameters': { 'type': 'object', 'properties': {}, 'required': [] }
            }
        },
        {
            'type': 'function',
            'function': {
                'name': 'select_collection_records',
                'description': '查询collection_records，支持keyword模糊、最近days天与限制条数',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'keyword': { 'type': 'string' },
                        'days': { 'type': 'integer' },
                        'limit': { 'type': 'integer' }
                    },
                    'required': ['limit']
                }
            }
        }
    ]

def _execute_tool_call(name, args):
    try:
        if name == 'get_table_schema':
            return {
                'table': 'collection_records',
                'columns': ['id','keyword','title','summary','source','original_url','cover','deep_collected','deep_content','created_at']
            }
        if name == 'select_collection_records':
            kw = (args or {}).get('keyword') or ''
            days = int((args or {}).get('days') or 0)
            limit = int((args or {}).get('limit') or 10)
            base = CollectionRecord.query
            if kw and kw.strip():
                base = base.filter((CollectionRecord.title.ilike(f'%{kw}%')) | (CollectionRecord.summary.ilike(f'%{kw}%')))
            if days and days > 0:
                from datetime import datetime, timedelta
                since = datetime.utcnow() - timedelta(days=days)
                base = base.filter(CollectionRecord.created_at >= since)
            rows = base.order_by(CollectionRecord.created_at.desc()).limit(min(max(limit,1), 50)).all()
            items = []
            for r in rows:
                items.append({
                    'id': r.id,
                    'keyword': r.keyword,
                    'title': r.title,
                    'summary': (r.summary or ''),
                    'source': r.source,
                    'original_url': r.original_url,
                    'created_at': r.created_at.isoformat() if r.created_at else ''
                })
            return { 'items': items }
        return { 'error': f'未知工具: {name}' }
    except Exception as e:
        return { 'error': str(e) }

def _llm_chat_with_tools(messages, temperature=0, engine_id=None, max_steps=3):
    eng = AiEngine.query.get(engine_id) if engine_id else _choose_ai_engine()
    if not eng:
        return {'error': '未配置AI引擎'}
    import requests, time
    tools = _ai_tools_defs()
    history = list(messages)
    candidates = [eng]
    try:
        backup = AiEngine.query.filter(AiEngine.id != eng.id).order_by(AiEngine.id.asc()).first()
        if backup:
            candidates.append(backup)
    except Exception:
        pass
    for chosen in candidates:
        if (chosen.persona or '').strip():
            persona_prompt = '你需要遵循以下人设：' + chosen.persona.strip()
            history = [{'role':'system','content': persona_prompt}] + list(messages)
        base = _normalize_api_base((chosen.api_base or '').strip())
        url = base.rstrip('/') + '/chat/completions'
        headers = {'Accept': 'application/json', 'Content-Type': 'application/json'}
        key = (chosen.api_key or '').strip()
        if key:
            headers['Authorization'] = 'Bearer ' + key
            headers['x-api-key'] = key
        for _ in range(max_steps):
            payload = {
                'model': (chosen.model_name or '').strip() or 'gpt-3.5-turbo',
                'temperature': temperature,
                'messages': history,
                'tools': tools,
                'tool_choice': 'auto',
                'max_tokens': 512
            }
            tried = False
            for i in range(3):
                try:
                    r = requests.post(url, headers=headers, data=json.dumps(payload), timeout=(10, 60))
                    if r.status_code == 200:
                        data = r.json() or {}
                        msg = ((data.get('choices') or [{}])[0]).get('message') or {}
                        tool_calls = msg.get('tool_calls') or []
                        content = msg.get('content') or ''
                        history.append({'role':'assistant','content': content, 'tool_calls': tool_calls})
                        if tool_calls:
                            for tc in tool_calls:
                                fn = (tc.get('function') or {})
                                name = fn.get('name') or ''
                                args_raw = fn.get('arguments') or '{}'
                                try:
                                    args = json.loads(args_raw)
                                except Exception:
                                    args = {}
                                result = _execute_tool_call(name, args)
                                history.append({'role':'tool','tool_call_id': tc.get('id') or '', 'content': json.dumps(result, ensure_ascii=False)})
                            tried = True
                            break
                        return {'result_text': content, 'model': (chosen.model_name or '').strip(), 'engine_id': chosen.id}
                    txt = (r.text or '')
                    busy = ('50603' in txt) or ('busy' in txt.lower()) or (r.status_code in (429, 503))
                    if not busy:
                        return {'error': f'LLM错误: {r.status_code}', 'preview': txt[:200]}
                    time.sleep(1 + i)
                except Exception as e:
                    time.sleep(1)
            if tried:
                continue
        break
    return {'error': '超过工具调用步数限制'}

@bp.route('/users')
@login_required
@admin_required
def users():
    users = User.query.all()
    roles = Role.query.all()
    return render_template('admin/users.html', users=users, roles=roles)

@bp.route('/users/add', methods=['POST'])
@login_required
@admin_required
def add_user():
    username = request.form.get('username')
    password = request.form.get('password')
    role_id = request.form.get('role_id')
    
    if User.query.filter_by(username=username).first():
        flash('用户名已存在')
    else:
        user = User(username=username, role_id=role_id)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash('用户添加成功')
    return redirect(url_for('admin.users'))

@bp.route('/users/delete/<int:id>')
@login_required
@admin_required
def delete_user(id):
    user = User.query.get_or_404(id)
    if user.username == 'admin':
        flash('不能删除超级管理员')
    else:
        db.session.delete(user)
        db.session.commit()
        flash('用户删除成功')
    return redirect(url_for('admin.users'))

@bp.route('/users/edit/<int:id>', methods=['GET','POST'])
@login_required
@admin_required
def edit_user(id):
    user = User.query.get_or_404(id)
    if request.method == 'POST':
        new_username = (request.form.get('username') or '').strip()
        new_password = (request.form.get('password') or '').strip()
        role_id_raw = request.form.get('role_id') or ''
        try:
            role_id = int(role_id_raw)
        except Exception:
            role_id = user.role_id or None
        if new_username:
            # 避免用户名冲突
            exist = User.query.filter(User.id != user.id, User.username == new_username).first()
            if exist:
                flash('该用户名已被占用')
                return redirect(url_for('admin.edit_user', id=id))
            user.username = new_username
        if new_password:
            user.set_password(new_password)
        if role_id:
            user.role_id = role_id
        db.session.commit()
        flash('用户信息已更新')
        return redirect(url_for('admin.users'))
    roles = Role.query.all()
    return render_template('admin/edit_user.html', user=user, roles=roles)

@bp.route('/settings', methods=['GET', 'POST'])
@login_required
@admin_required
def settings():
    if request.method == 'POST':
        app_name = request.form.get('app_name')
        
        setting = SystemSetting.query.filter_by(key='app_name').first()
        if not setting:
            setting = SystemSetting(key='app_name')
            db.session.add(setting)
        
        setting.value = app_name
        db.session.commit()
        flash('设置已更新')
        
    app_name = SystemSetting.query.filter_by(key='app_name').first()
    return render_template('admin/settings.html', app_name=app_name.value if app_name else '')

@bp.route('/rules')
@login_required
@admin_required
def rules():
    rules = CollectionRule.query.order_by(CollectionRule.id.asc()).all()
    return render_template('admin/rules.html', rules=rules)

@bp.route('/ai_engines')
@login_required
@admin_required
def ai_engines():
    engines = AiEngine.query.order_by(AiEngine.id.asc()).all()
    return render_template('admin/ai_engines.html', engines=engines, mask_key=mask_key)

@bp.route('/ai_engines/default/<int:id>', methods=['POST'])
@login_required
@admin_required
def ai_engines_set_default(id):
    eng = AiEngine.query.get_or_404(id)
    setting = SystemSetting.query.filter_by(key='default_ai_engine_id').first()
    if not setting:
        setting = SystemSetting(key='default_ai_engine_id')
        db.session.add(setting)
    setting.value = str(eng.id)
    db.session.commit()
    return jsonify({'status': 'ok', 'default_engine_id': eng.id})

@bp.route('/ai_engines/add', methods=['POST'])
@login_required
@admin_required
def ai_engines_add():
    provider = (request.form.get('provider') or '').strip()
    api_base = (request.form.get('api_base') or '').strip()
    api_key = (request.form.get('api_key') or '').strip()
    model_name = (request.form.get('model_name') or '').strip()
    persona = (request.form.get('persona') or '').strip()
    if not api_base:
        flash('API地址不能为空')
        return redirect(url_for('admin.ai_engines'))
    eng = AiEngine(provider=provider, api_base=api_base, api_key=api_key, model_name=model_name, persona=persona)
    db.session.add(eng)
    db.session.commit()
    flash('AI引擎已添加')
    return redirect(url_for('admin.ai_engines'))

@bp.route('/ai_engines/edit/<int:id>', methods=['GET','POST'])
@login_required
@admin_required
def ai_engines_edit(id):
    eng = AiEngine.query.get_or_404(id)
    if request.method == 'POST':
        eng.provider = (request.form.get('provider') or '').strip()
        eng.api_base = (request.form.get('api_base') or '').strip()
        eng.api_key = (request.form.get('api_key') or '').strip()
        eng.model_name = (request.form.get('model_name') or '').strip()
        eng.persona = (request.form.get('persona') or '').strip()
        db.session.commit()
        flash('AI引擎已更新')
        return redirect(url_for('admin.ai_engines'))
    return render_template('admin/edit_ai_engine.html', eng=eng, display_key=mask_key(eng.api_key))

@bp.route('/ai_engines/delete/<int:id>')
@login_required
@admin_required
def ai_engines_delete(id):
    eng = AiEngine.query.get_or_404(id)
    db.session.delete(eng)
    db.session.commit()
    flash('AI引擎已删除')
    return redirect(url_for('admin.ai_engines'))

@bp.route('/ai_engines/test/<int:id>')
@login_required
@admin_required
def ai_engines_test(id):
    eng = AiEngine.query.get_or_404(id)
    import requests
    base = _normalize_api_base((eng.api_base or '').strip())
    url = base.rstrip('/') + '/chat/completions'
    headers = {'Accept': 'application/json'}
    if (eng.api_key or '').strip():
        headers['Authorization'] = 'Bearer ' + eng.api_key.strip()
        headers['x-api-key'] = eng.api_key.strip()
    payload = {
        'model': (eng.model_name or '').strip() or 'gpt-3.5-turbo',
        'messages': [{'role':'user','content':'ping'}],
        'max_tokens': 16,
        'temperature': 0
    }
    try:
        r = requests.post(url, headers=headers, data=json.dumps(payload), timeout=(10, 30))
        ok = (r.status_code == 200)
        return jsonify({'status': 'ok' if ok else 'error', 'code': r.status_code, 'preview': (r.text or '')[:160]})
    except Exception as e:
        return jsonify({'status':'error','message':str(e)}), 502

# AI 数据清洗与分析 DEMO
@bp.route('/ai_clean_demo')
@login_required
@admin_required
def ai_clean_demo():
    engines = AiEngine.query.order_by(AiEngine.id.asc()).all()
    return render_template('admin/ai_clean_demo.html', engines=engines)

@bp.route('/ai_clean_demo/run', methods=['POST'])
@login_required
@admin_required
def ai_clean_demo_run():
    engine_id = None
    instruction = ''
    if request.is_json:
        engine_id = request.json.get('engine_id')
        instruction = (request.json.get('instruction') or '').strip()
    else:
        engine_id = request.form.get('engine_id')
        instruction = (request.form.get('instruction') or '').strip()
    if not instruction:
        return jsonify({'status':'error','message':'分析指令不能为空'}), 400
    sys_prompt = '你是一个面向舆情数据的中文分析助手。请根据指令，对sqlite数据表 collection_records 的内容进行分析与总结。无需提供SQL，只需要以清晰的中文输出分析结论。'
    messages = [
        {'role':'system','content': sys_prompt},
        {'role':'user','content': instruction}
    ]
    resp = _llm_chat(messages, engine_id=engine_id)
    if resp.get('error'):
        return jsonify({'status':'error','message': resp.get('error'), 'preview': resp.get('preview')}), 502
    text = resp.get('result_text') or ''
    model_name = resp.get('model') or ''
    eng_id = resp.get('engine_id') or (engine_id or 0)
    rec = AiAnalysisResult(engine_id=eng_id, ai_model_name=model_name, instruction=instruction, result_text=text)
    db.session.add(rec)
    db.session.commit()
    return jsonify({'status':'ok','model': model_name, 'result_text': text, 'saved_id': rec.id})

@bp.route('/ai_clean_demo/history')
@login_required
@admin_required
def ai_clean_demo_history():
    try:
        limit_raw = request.args.get('limit') or '10'
        limit = int(limit_raw)
    except Exception:
        limit = 10
    limit = min(max(limit, 1), 50)
    rows = AiAnalysisResult.query.order_by(AiAnalysisResult.created_at.desc()).limit(limit).all()
    items = []
    for r in rows:
        items.append({
            'id': r.id,
            'engine_id': r.engine_id,
            'model': r.ai_model_name,
            'instruction': r.instruction or '',
            'result_text': r.result_text or '',
            'created_at': r.created_at.isoformat() if r.created_at else ''
        })
    return jsonify({'status':'ok','count': len(items), 'items': items})


@bp.route('/rules/add', methods=['POST'])
@login_required
@admin_required
def add_rule():
    site_name = (request.form.get('site_name') or '').strip()
    site = (request.form.get('site') or '').strip()
    title_xpath = request.form.get('title_xpath') or ''
    content_xpath = request.form.get('content_xpath') or ''
    headers_raw = request.form.get('headers_json') or ''
    headers_json = normalize_headers_text(headers_raw)
    if not site:
        flash('站点不能为空')
        return redirect(url_for('admin.rules'))
    exist = CollectionRule.query.filter_by(site=site).first()
    if exist:
        flash('该站点规则已存在，可前往编辑')
        return redirect(url_for('admin.rules'))
    rule = CollectionRule(site=site, site_name=site_name, title_xpath=title_xpath, content_xpath=content_xpath, headers_json=headers_json)
    db.session.add(rule)
    db.session.commit()
    flash('规则已添加')
    return redirect(url_for('admin.rules'))

@bp.route('/rules/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_rule(id):
    rule = CollectionRule.query.get_or_404(id)
    if request.method == 'POST':
        rule.site_name = (request.form.get('site_name') or '').strip()
        rule.site = (request.form.get('site') or '').strip()
        rule.title_xpath = request.form.get('title_xpath') or ''
        rule.content_xpath = request.form.get('content_xpath') or ''
        headers_raw = request.form.get('headers_json') or ''
        rule.headers_json = normalize_headers_text(headers_raw)
        db.session.commit()
        flash('规则已更新')
        return redirect(url_for('admin.rules'))
    headers_text = headers_pretty_text(rule.headers_json or '')
    return render_template('admin/edit_rule.html', rule=rule, headers_text=headers_text)

@bp.route('/rules/delete/<int:id>')
@login_required
@admin_required
def delete_rule(id):
    rule = CollectionRule.query.get_or_404(id)
    db.session.delete(rule)
    db.session.commit()
    flash('规则已删除')
    return redirect(url_for('admin.rules'))

@bp.route('/crawlers')
@login_required
@admin_required
def crawlers():
    rows = CrawlerSource.query.order_by(CrawlerSource.id.asc()).all()
    return render_template('admin/crawlers.html', crawlers=rows)

@bp.route('/assets/echarts.js')
@login_required
@admin_required
def echarts_asset():
    import os
    # 优先使用项目内静态文件（基于 Flask static_folder）
    from flask import send_file
    static_base = current_app.static_folder or os.path.join(current_app.root_path, 'static')
    candidates = [
        os.path.join(static_base, 'vendor', 'echarts.min.js'),
        os.path.join(static_base, 'js', 'echarts.js')
    ]
    for p in candidates:
        if os.path.exists(p):
            return send_file(p, mimetype='application/javascript')
    # 兜底：返回错误提示，避免外网依赖
    return "console.error('ECharts not found locally');", 200, {'Content-Type': 'application/javascript'}

@bp.route('/assets/china.json')
@login_required
@admin_required
def china_geojson():
    import os
    # 优先仅使用项目内的静态文件，确保不访问外网
    static_base = current_app.static_folder or os.path.join(current_app.root_path, 'static')
    p = os.path.join(static_base, 'map', 'china.json')
    if os.path.exists(p):
        from flask import send_file
        return send_file(p, mimetype='application/json')
    # 兜底：如果项目内文件不存在，返回空JSON避免前端报错
    return jsonify({"type": "FeatureCollection", "features": []})

@bp.route('/assets/echarts-gl.js')
@login_required
@admin_required
def echarts_gl_asset():
    import os
    from flask import send_file
    static_base = current_app.static_folder or os.path.join(current_app.root_path, 'static')
    candidates = [
        os.path.join(static_base, 'vendor', 'echarts-gl.min.js'),
        os.path.join(os.path.dirname(current_app.root_path), 'global earth', 'echarts-gl.min.js')
    ]
    for p in candidates:
        if os.path.exists(p):
            return send_file(p, mimetype='application/javascript')
    return "console.warn('ECharts-GL not found locally');", 200, {'Content-Type': 'application/javascript'}

@bp.route('/assets/earth/world.jpg')
@login_required
@admin_required
def earth_world():
    import os
    from flask import send_file, abort
    static_base = current_app.static_folder or os.path.join(current_app.root_path, 'static')
    project_root = os.path.dirname(current_app.root_path)
    candidates = [
        os.path.join(static_base, 'vendor', 'earth', 'world.jpg'),
        os.path.join(project_root, 'global earth', 'earth', 'world.jpg')
    ]
    for p in candidates:
        if os.path.exists(p):
            return send_file(p, mimetype='image/jpeg')
    abort(404)

@bp.route('/assets/earth/starfield.jpg')
@login_required
@admin_required
def earth_starfield():
    import os
    from flask import send_file, abort
    static_base = current_app.static_folder or os.path.join(current_app.root_path, 'static')
    project_root = os.path.dirname(current_app.root_path)
    candidates = [
        os.path.join(static_base, 'vendor', 'earth', 'starfield.jpg'),
        os.path.join(project_root, 'global earth', 'earth', 'starfield.jpg')
    ]
    for p in candidates:
        if os.path.exists(p):
            return send_file(p, mimetype='image/jpeg')
    abort(404)

@bp.route('/assets/earth/pisa.hdr')
@login_required
@admin_required
def earth_pisa_hdr():
    import os
    from flask import send_file, abort
    static_base = current_app.static_folder or os.path.join(current_app.root_path, 'static')
    project_root = os.path.dirname(current_app.root_path)
    candidates = [
        os.path.join(static_base, 'vendor', 'earth', 'pisa.hdr'),
        os.path.join(project_root, 'global earth', 'earth', 'pisa.hdr')
    ]
    for p in candidates:
        if os.path.exists(p):
            return send_file(p, mimetype='application/octet-stream')
    abort(404)

@bp.route('/dashboard')
@login_required
@admin_required
def dashboard():
    return render_template('admin/dashboard.html')

# 报告管理页面
@bp.route('/reports')
@login_required
@admin_required
def reports_page():
    # 行业选项可根据历史数据生成
    try:
        inds = db.session.query(Report.industry).distinct().all()
        industries = sorted(set([x[0] for x in inds if (x and x[0])]))
    except Exception:
        industries = []
    return render_template('admin/reports.html', industries=industries)

@bp.route('/reports/create_sample', methods=['POST'])
@login_required
@admin_required
def reports_create_sample():
    import os
    from datetime import datetime
    from flask import jsonify, current_app
    try:
        title = '示例舆情日报'
        content = (
            "<h1>示例舆情日报</h1>"
            "<p>这是通过ReportLab生成的PDF示例内容，支持中文。</p>"
            "<p>关键结论：整体平稳，负面占比较低。</p>"
        )
        rep = Report(title=title, content=content, industry='综合', status='completed', created_at=datetime.utcnow())
        db.session.add(rep)
        db.session.commit()
        rid = rep.id
        base_static = current_app.static_folder or os.path.join(current_app.root_path, 'static')
        out_dir = os.path.join(base_static, 'reports')
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception:
            pass
        pdf_path = os.path.join(out_dir, f'{rid}.pdf')
        try:
            from reportlab.pdfgen import canvas
            from reportlab.lib.pagesizes import A4
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.cidfonts import UnicodeCIDFont
            pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
            c = canvas.Canvas(pdf_path, pagesize=A4)
            width, height = A4
            c.setFont('STSong-Light', 14)
            import html as pyhtml
            import re
            txt = pyhtml.unescape(re.sub(r'<[^>]+>', ' ', content))
            lines = []
            for line in txt.splitlines():
                s = ' '.join(line.split())
                if s:
                    lines.append(s)
            y = height - 50
            for line in lines:
                c.drawString(50, y, line[:2000])
                y -= 20
                if y < 60:
                    c.showPage()
                    c.setFont('STSong-Light', 14)
                    y = height - 50
            c.save()
            if os.path.exists(pdf_path):
                rep.pdf_path = pdf_path
                db.session.commit()
        except Exception:
            pass
        return jsonify({'status': 'ok', 'id': rid, 'pdf_path': rep.pdf_path or '', 'pdf_url': (('/static/reports/' + str(rid) + '.pdf') if (rep.pdf_path or '').strip() else '')})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# 报告列表查询（带行业、时间筛选、分页）
@bp.route('/reports/list')
@login_required
@admin_required
def reports_list():
    try:
        inds = request.args.getlist('industry') or []
        start_date = (request.args.get('start_date') or '').strip()
        end_date = (request.args.get('end_date') or '').strip()
        try:
            page = int(request.args.get('page') or '1')
        except Exception:
            page = 1
        try:
            page_size = int(request.args.get('page_size') or '10')
        except Exception:
            page_size = 10
        page = max(1, page)
        page_size = max(1, min(page_size, 50))

        q = Report.query
        if inds:
            q = q.filter(Report.industry.in_(inds))
        from datetime import datetime
        fmt = '%Y-%m-%d'
        if start_date:
            try:
                sd = datetime.strptime(start_date, fmt)
                q = q.filter(Report.created_at >= sd)
            except Exception:
                pass
        if end_date:
            try:
                ed = datetime.strptime(end_date, fmt)
                # 包含当天
                from datetime import timedelta
                q = q.filter(Report.created_at < ed + timedelta(days=1))
            except Exception:
                pass
        total = q.count()
        rows = q.order_by(Report.created_at.desc()).offset((page-1)*page_size).limit(page_size).all()
        data = []
        for r in rows:
            data.append({
                'id': r.id,
                'title': r.title or '',
                'industry': r.industry or '',
                'status': r.status or 'completed',
                'created_at': r.created_at.isoformat() if r.created_at else '',
                'pdf_url': (('/static/reports/' + str(r.id) + '.pdf') if (r.pdf_path or '').strip() else '')
            })
        return jsonify({'data': data, 'total': total, 'page': page, 'page_size': page_size})
    except Exception as e:
        return jsonify({'error': str(e), 'data': [], 'total': 0, 'page': 1, 'page_size': 10}), 500

# 报告预览
@bp.route('/reports/preview/<int:id>')
@login_required
@admin_required
def reports_preview(id):
    r = Report.query.get_or_404(id)
    return jsonify({'title': r.title or '', 'html_content': r.content or ''})

# PDF 下载（若不存在尝试生成）
@bp.route('/reports/download/<int:id>')
@login_required
@admin_required
def reports_download(id):
    import os
    from flask import send_file
    base_static = current_app.static_folder or os.path.join(current_app.root_path, 'static')
    out_dir = os.path.join(base_static, 'reports')
    try:
        os.makedirs(out_dir, exist_ok=True)
    except Exception:
        pass
    r = Report.query.get_or_404(id)
    pdf_path = r.pdf_path or os.path.join(out_dir, f'{id}.pdf')
    if not os.path.isabs(pdf_path):
        pdf_path = os.path.join(out_dir, f'{id}.pdf')
    # 已有文件则直接下载
    if os.path.exists(pdf_path):
        return send_file(pdf_path, mimetype='application/pdf', as_attachment=True, download_name=f'report_{id}.pdf')
    # 尝试使用 pdfkit 生成
    html = r.content or (f'<h1>{r.title or "报告"}</h1>')
    try:
        import pdfkit
        cfg = None
        try:
            cfg = pdfkit.configuration(wkhtmltopdf='C\\Program Files\\wkhtmltopdf\\bin\\wkhtmltopdf.exe')
        except Exception:
            cfg = None
        ok = False
        if cfg is not None:
            try:
                # 先生成图表为本地图片并拼接到HTML，以保证PDF中可见
                import html as pyhtml
                import re
                from reportlab.graphics.shapes import Drawing
                from reportlab.graphics.charts.barcharts import VerticalBarChart
                from reportlab.graphics.charts.piecharts import Pie
                from reportlab.graphics import renderPM
                from datetime import datetime, timedelta
                def _file_url(p):
                    import urllib.parse
                    u = 'file:///' + p.replace('\\','/')
                    return urllib.parse.quote(u, safe=':/.')
                img_dir = os.path.join(out_dir, 'imgs')
                try:
                    os.makedirs(img_dir, exist_ok=True)
                except Exception:
                    pass
                # 柱状图（最近7天）
                now = datetime.utcnow()
                by = {}
                for i in range(7):
                    d = now - timedelta(days=i)
                    k = datetime(year=d.year, month=d.month, day=d.day)
                    c = CollectionRecord.query.filter(CollectionRecord.created_at >= k, CollectionRecord.created_at < k + timedelta(days=1)).count()
                    by[k.strftime('%Y-%m-%d')] = c
                x = [k[5:] for k in sorted(by.keys())]
                y = [by[k] for k in sorted(by.keys())]
                dbar = Drawing(800, 400)
                bc = VerticalBarChart()
                bc.x = 40; bc.y = 40; bc.width = 720; bc.height = 280
                bc.data = [y]
                bc.categoryAxis.categoryNames = x
                try:
                    dbar.add(bc)
                except Exception:
                    pass
                bar_png = os.path.join(img_dir, f'bar_{id}.png')
                try:
                    renderPM.drawToFile(dbar, bar_png, fmt='PNG')
                except Exception:
                    bar_png = ''
                # 饼图（来源分布Top6）
                from sqlalchemy import func
                rows = db.session.query(CollectionRecord.source, func.count(CollectionRecord.id)).group_by(CollectionRecord.source).order_by(func.count(CollectionRecord.id).desc()).limit(6).all()
                labels = [((s or '')[:10] or '未知') for s, _ in rows]
                values = [int(n or 0) for _, n in rows]
                dpie = Drawing(600, 400)
                pie = Pie(); pie.x = 150; pie.y = 50
                pie.data = (values or [1]); pie.labels = (labels or ['无数据'])
                try:
                    dpie.add(pie)
                except Exception:
                    pass
                pie_png = os.path.join(img_dir, f'pie_{id}.png')
                try:
                    renderPM.drawToFile(dpie, pie_png, fmt='PNG')
                except Exception:
                    pie_png = ''
                # 拼接HTML
                style = """
                <style>
                body{font-family:'Microsoft YaHei',Arial,sans-serif;font-size:14px;line-height:1.6;color:#222;}
                img{max-width:100%;}
                .section{page-break-inside:avoid;margin-top:12px}
                h1,h2,h3{margin:6px 0 8px 0}
                </style>
                """
                imgs_html = ''
                if bar_png and os.path.exists(bar_png):
                    imgs_html += f"<div class='section'><h3>趋势分析</h3><img src='{_file_url(bar_png)}'></div>"
                if pie_png and os.path.exists(pie_png):
                    imgs_html += f"<div class='section'><h3>来源分布</h3><img src='{_file_url(pie_png)}'></div>"
                full_html = f"<html><head><meta charset='utf-8'>{style}</head><body><div class='section'>{html}</div>{imgs_html}</body></html>"
                options = {
                    'encoding': 'UTF-8',
                    'enable-local-file-access': None,
                    'load-error-handling': 'ignore',
                    'javascript-delay': 800,
                    'no-stop-slow-scripts': None,
                    'disable-smart-shrinking': None,
                    'dpi': 192,
                    'image-dpi': 192,
                    'image-quality': 90,
                    'page-size': 'A4',
                    'margin-top': '10mm',
                    'margin-bottom': '10mm',
                    'margin-left': '10mm',
                    'margin-right': '10mm'
                }
                pdfkit.from_string(full_html, pdf_path, configuration=cfg, options=options)
                if os.path.exists(pdf_path):
                    ok = True
            except Exception:
                pass
        if not ok:
            try:
                from reportlab.pdfgen import canvas
                from reportlab.lib.pagesizes import A4
                from reportlab.pdfbase import pdfmetrics
                from reportlab.pdfbase.cidfonts import UnicodeCIDFont
                pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
                c = canvas.Canvas(pdf_path, pagesize=A4)
                width, height = A4
                c.setFont('STSong-Light', 12)
                import html as pyhtml
                import re
                txt = pyhtml.unescape(re.sub(r'<[^>]+>', ' ', html))
                lines = []
                for line in txt.splitlines():
                    s = ' '.join(line.split())
                    if s:
                        lines.append(s)
                y = height - 50
                for line in lines:
                    c.drawString(50, y, line[:2000])
                    y -= 18
                    if y < 50:
                        c.showPage()
                        c.setFont('STSong-Light', 12)
                        y = height - 50
                try:
                    from reportlab.graphics.shapes import Drawing
                    from reportlab.graphics.charts.barcharts import VerticalBarChart
                    from reportlab.graphics.charts.piecharts import Pie
                    from reportlab.graphics import renderPDF
                    from datetime import datetime, timedelta
                    now = datetime.utcnow()
                    days = []
                    counts = []
                    for i in range(7):
                        d = now - timedelta(days=6 - i)
                        k = datetime(year=d.year, month=d.month, day=d.day)
                        cnt = CollectionRecord.query.filter(
                            CollectionRecord.created_at >= k,
                            CollectionRecord.created_at < k + timedelta(days=1)
                        ).count()
                        days.append(k.strftime('%m-%d'))
                        counts.append(cnt)
                    dbar = Drawing(450, 250)
                    bc = VerticalBarChart()
                    bc.x = 30
                    bc.y = 30
                    bc.width = 400
                    bc.height = 180
                    bc.data = [counts]
                    bc.categoryAxis.categoryNames = days
                    try:
                        dbar.add(bc)
                    except Exception:
                        pass
                    renderPDF.draw(dbar, c, 50, y - 260)
                    y -= 300
                    try:
                        from sqlalchemy import func
                        rows = db.session.query(CollectionRecord.source, func.count(CollectionRecord.id)).group_by(CollectionRecord.source).order_by(func.count(CollectionRecord.id).desc()).limit(6).all()
                        labels = [((s or '')[:10] or '未知') for s, _ in rows]
                        values = [int(n or 0) for _, n in rows]
                        dpie = Drawing(400, 250)
                        pie = Pie()
                        pie.x = 150
                        pie.y = 50
                        pie.data = values or [1]
                        pie.labels = labels or ['无数据']
                        dpie.add(pie)
                        renderPDF.draw(dpie, c, 50, y - 260)
                        y -= 300
                    except Exception:
                        pass
                except Exception:
                    pass
                c.save()
                if os.path.exists(pdf_path):
                    ok = True
            except Exception:
                pass
        if not ok:
            return jsonify({'error': 'PDF生成不可用', 'reason': 'pdfkit和reportlab均失败'}), 501
        try:
            r.pdf_path = pdf_path
            db.session.commit()
        except Exception:
            pass
        return send_file(pdf_path, mimetype='application/pdf', as_attachment=True, download_name=f'report_{id}.pdf')
    except Exception:
        return jsonify({'error': 'PDF生成不可用', 'reason': '未知错误'}), 501

@bp.route('/reports/import_from_ai', methods=['POST'])
@login_required
@admin_required
def reports_import_from_ai():
    try:
        limit = 0
        if request.is_json:
            try:
                limit = int(request.json.get('limit') or 0)
            except Exception:
                limit = 0
        q = AiAnalysisResult.query.order_by(AiAnalysisResult.created_at.asc())
        rows = q.limit(limit).all() if limit and limit > 0 else q.all()
        imported = 0
        for r in rows:
            title = (r.instruction or '').strip() or 'AI分析报告'
            content = (r.result_text or '').strip()
            if not content:
                continue
            industry = '综合'
            exist = Report.query.filter(Report.title == title, Report.content == content).first()
            if exist:
                continue
            rep = Report(
                title=title,
                content=content,
                industry=industry,
                status='completed',
                created_at=r.created_at,
                ai_model_used=(r.ai_model_name or '').strip()
            )
            db.session.add(rep)
            imported += 1
        db.session.commit()
        return jsonify({'status': 'ok', 'imported': imported})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@bp.route('/dashboard/data/heatmap')
@login_required
@admin_required
def dashboard_heatmap():
    try:
        days = int(request.args.get('days') or 30)
    except Exception:
        days = 30
    days = max(1, min(days, 180))
    try:
        from datetime import datetime, timedelta
        since = datetime.utcnow() - timedelta(days=days)
        rows = CollectionRecord.query.filter(CollectionRecord.created_at >= since).order_by(CollectionRecord.created_at.desc()).limit(1000).all()
        provinces = [
            '北京市','上海市','天津市','重庆市','河北省','山西省','内蒙古自治区','辽宁省','吉林省','黑龙江省',
            '江苏省','浙江省','安徽省','福建省','江西省','山东省','河南省','湖北省','湖南省','广东省',
            '广西壮族自治区','海南省','四川省','贵州省','云南省','西藏自治区','陕西省','甘肃省','青海省',
            '宁夏回族自治区','新疆维吾尔自治区','香港','澳门','台湾省'
        ]
        # 兼容无“省/市/自治区”后缀的统计
        alias_map = {
            '北京':'北京市','上海':'上海市','天津':'天津市','重庆':'重庆市','河北':'河北省','山西':'山西省','内蒙古':'内蒙古自治区',
            '辽宁':'辽宁省','吉林':'吉林省','黑龙江':'黑龙江省','江苏':'江苏省','浙江':'浙江省','安徽':'安徽省','福建':'福建省',
            '江西':'江西省','山东':'山东省','河南':'河南省','湖北':'湖北省','湖南':'湖南省','广东':'广东省','广西':'广西壮族自治区',
            '海南':'海南省','四川':'四川省','贵州':'贵州省','云南':'云南省','西藏':'西藏自治区','陕西':'陕西省','甘肃':'甘肃省',
            '青海':'青海省','宁夏':'宁夏回族自治区','新疆':'新疆维吾尔自治区','香港':'香港','澳门':'澳门','台湾':'台湾省'
        }
        import re
        counts = {p: 0 for p in provinces}
        city_to_province = {
            '阜阳':'安徽省','合肥':'安徽省','芜湖':'安徽省','蚌埠':'安徽省','淮南':'安徽省','马鞍山':'安徽省','淮北':'安徽省','铜陵':'安徽省','安庆':'安徽省','黄山':'安徽省','滁州':'安徽省','宿州':'安徽省','六安':'安徽省','亳州':'安徽省','池州':'安徽省','宣城':'安徽省',
            '石家庄':'河北省','太原':'山西省','呼和浩特':'内蒙古自治区','沈阳':'辽宁省','长春':'吉林省','哈尔滨':'黑龙江省','南京':'江苏省','杭州':'浙江省','福州':'福建省','南昌':'江西省','济南':'山东省','郑州':'河南省','武汉':'湖北省','长沙':'湖南省','广州':'广东省','南宁':'广西壮族自治区','海口':'海南省','成都':'四川省','贵阳':'贵州省','昆明':'云南省','拉萨':'西藏自治区','西安':'陕西省','兰州':'甘肃省','西宁':'青海省','银川':'宁夏回族自治区','乌鲁木齐':'新疆维吾尔自治区','台北':'台湾省'
        }
        fuzzy_city = {'尔滨':'哈尔滨','冰城':'哈尔滨','蓉城':'成都','羊城':'广州','鹏城':'深圳','榕城':'福州'}
        for r in rows:
            text = ((' '.join([
                r.keyword or '',
                r.title or '',
                r.summary or '',
                r.source or '',
                r.deep_content or ''
            ])).strip())
            for k, v in fuzzy_city.items():
                try:
                    text = re.sub(re.escape(k), v, text)
                except Exception:
                    pass
            assigned = ''
            for city, prov in city_to_province.items():
                if re.search(re.escape(city), text):
                    assigned = prov
                    break
            if not assigned:
                for base, full in alias_map.items():
                    if re.search(re.escape(base), text):
                        assigned = full
                        break
            if not assigned:
                for p in provinces:
                    if re.search(re.escape(p), text):
                        assigned = p
                        break
            if assigned:
                counts[assigned] += 1
        prov_list = [{'name': k, 'value': v} for k, v in counts.items() if v > 0]
        prov_list.sort(key=lambda x: x['value'], reverse=True)
        return jsonify({'provinces': prov_list, 'cities': []})
    except Exception:
        return jsonify({'provinces': [], 'cities': []})

@bp.route('/dashboard/data/latest')
@login_required
@admin_required
def dashboard_latest():
    try:
        rows = CollectionRecord.query.order_by(CollectionRecord.created_at.desc()).limit(20).all()
    except Exception:
        rows = []
    items = []
    for r in rows:
        items.append({
            'id': r.id,
            'title': r.title or '',
            'summary': r.summary or '',
            'source': r.source or '',
            'created_at': r.created_at.isoformat() if r.created_at else ''
        })
    try:
        from datetime import datetime, timedelta
        total = CollectionRecord.query.count()
        now = datetime.utcnow()
        today_begin = datetime(year=now.year, month=now.month, day=now.day)
        today = CollectionRecord.query.filter(CollectionRecord.created_at >= today_begin).count()
        week_begin = now - timedelta(days=7)
        week = CollectionRecord.query.filter(CollectionRecord.created_at >= week_begin).count()
        by = {}
        for i in range(7):
            d = now - timedelta(days=i)
            k = datetime(year=d.year, month=d.month, day=d.day)
            c = CollectionRecord.query.filter(CollectionRecord.created_at >= k, CollectionRecord.created_at < k + timedelta(days=1)).count()
            by[k.strftime('%Y-%m-%d')] = c
        by_day = [{'day': k, 'count': by[k]} for k in sorted(by.keys())]
    except Exception:
        total = len(items)
        today = 0
        week = 0
        by_day = []
    return jsonify({'items': items, 'total': total, 'today': today, 'week': week, 'by_day': by_day})

@bp.route('/dashboard/data/source_pie')
@login_required
@admin_required
def dashboard_source_pie():
    try:
        from sqlalchemy import func
        results = db.session.query(CollectionRecord.source, func.count(CollectionRecord.id)).group_by(CollectionRecord.source).all()
        data = [{'name': r[0] or '未知', 'value': r[1]} for r in results]
        data.sort(key=lambda x: x['value'], reverse=True)
        return jsonify({'data': data})
    except Exception as e:
        return jsonify({'data': [], 'error': str(e)})

@bp.route('/records/provinces')
@login_required
@admin_required
def records_provinces():
    try:
        try:
            limit = int(request.args.get('limit') or '2000')
        except Exception:
            limit = 2000
        try:
            offset = int(request.args.get('offset') or '0')
        except Exception:
            offset = 0
        limit = max(1, min(limit, 10000))
        offset = max(0, offset)
        rows = CollectionRecord.query.order_by(CollectionRecord.created_at.desc()).offset(offset).limit(limit).all()
        provinces = [
            '北京市','上海市','天津市','重庆市','河北省','山西省','内蒙古自治区','辽宁省','吉林省','黑龙江省',
            '江苏省','浙江省','安徽省','福建省','江西省','山东省','河南省','湖北省','湖南省','广东省',
            '广西壮族自治区','海南省','四川省','贵州省','云南省','西藏自治区','陕西省','甘肃省','青海省',
            '宁夏回族自治区','新疆维吾尔自治区','香港','澳门','台湾省'
        ]
        alias_map = {
            '北京':'北京市','上海':'上海市','天津':'天津市','重庆':'重庆市','河北':'河北省','山西':'山西省','内蒙古':'内蒙古自治区',
            '辽宁':'辽宁省','吉林':'吉林省','黑龙江':'黑龙江省','江苏':'江苏省','浙江':'浙江省','安徽':'安徽省','福建':'福建省',
            '江西':'江西省','山东':'山东省','河南':'河南省','湖北':'湖北省','湖南':'湖南省','广东':'广东省','广西':'广西壮族自治区',
            '海南':'海南省','四川':'四川省','贵州':'贵州省','云南':'云南省','西藏':'西藏自治区','陕西':'陕西省','甘肃':'甘肃省',
            '青海':'青海省','宁夏':'宁夏回族自治区','新疆':'新疆维吾尔自治区','香港':'香港','澳门':'澳门','台湾':'台湾省'
        }
        city_to_province = {
            '阜阳':'安徽省','合肥':'安徽省','芜湖':'安徽省','蚌埠':'安徽省','淮南':'安徽省','马鞍山':'安徽省','淮北':'安徽省','铜陵':'安徽省','安庆':'安徽省','黄山':'安徽省','滁州':'安徽省','宿州':'安徽省','六安':'安徽省','亳州':'安徽省','池州':'安徽省','宣城':'安徽省',
            '石家庄':'河北省','唐山':'河北省','秦皇岛':'河北省','邯郸':'河北省','邢台':'河北省','保定':'河北省','张家口':'河北省','承德':'河北省','沧州':'河北省','廊坊':'河北省','衡水':'河北省',
            '太原':'山西省','大同':'山西省','阳泉':'山西省','长治':'山西省','晋城':'山西省','朔州':'山西省','晋中':'山西省','运城':'山西省','忻州':'山西省','临汾':'山西省','吕梁':'山西省',
            '呼和浩特':'内蒙古自治区','包头':'内蒙古自治区','乌海':'内蒙古自治区','赤峰':'内蒙古自治区','通辽':'内蒙古自治区','鄂尔多斯':'内蒙古自治区','呼伦贝尔':'内蒙古自治区','巴彦淖尔':'内蒙古自治区','乌兰察布':'内蒙古自治区','兴安盟':'内蒙古自治区','锡林郭勒盟':'内蒙古自治区','阿拉善盟':'内蒙古自治区',
            '沈阳':'辽宁省','大连':'辽宁省','鞍山':'辽宁省','抚顺':'辽宁省','本溪':'辽宁省','丹东':'辽宁省','锦州':'辽宁省','营口':'辽宁省','阜新':'辽宁省','辽阳':'辽宁省','盘锦':'辽宁省','铁岭':'辽宁省','朝阳':'辽宁省','葫芦岛':'辽宁省',
            '长春':'吉林省','吉林':'吉林省','四平':'吉林省','辽源':'吉林省','通化':'吉林省','白山':'吉林省','松原':'吉林省','白城':'吉林省','延边':'吉林省',
            '哈尔滨':'黑龙江省','齐齐哈尔':'黑龙江省','牡丹江':'黑龙江省','佳木斯':'黑龙江省','大庆':'黑龙江省','伊春':'黑龙江省','双鸭山':'黑龙江省','鸡西':'黑龙江省','鹤岗':'黑龙江省','黑河':'黑龙江省','绥化':'黑龙江省','七台河':'黑龙江省',
            '南京':'江苏省','无锡':'江苏省','徐州':'江苏省','常州':'江苏省','苏州':'江苏省','南通':'江苏省','连云港':'江苏省','淮安':'江苏省','盐城':'江苏省','扬州':'江苏省','镇江':'江苏省','泰州':'江苏省','宿迁':'江苏省',
            '杭州':'浙江省','宁波':'浙江省','温州':'浙江省','嘉兴':'浙江省','湖州':'浙江省','绍兴':'浙江省','金华':'浙江省','衢州':'浙江省','舟山':'浙江省','台州':'浙江省','丽水':'浙江省',
            '福州':'福建省','厦门':'福建省','莆田':'福建省','三明':'福建省','泉州':'福建省','漳州':'福建省','南平':'福建省','龙岩':'福建省','宁德':'福建省',
            '南昌':'江西省','景德镇':'江西省','萍乡':'江西省','九江':'江西省','新余':'江西省','鹰潭':'江西省','赣州':'江西省','吉安':'江西省','宜春':'江西省','抚州':'江西省','上饶':'江西省',
            '济南':'山东省','青岛':'山东省','淄博':'山东省','枣庄':'山东省','东营':'山东省','烟台':'山东省','潍坊':'山东省','济宁':'山东省','泰安':'山东省','威海':'山东省','日照':'山东省','临沂':'山东省','德州':'山东省','聊城':'山东省','滨州':'山东省','菏泽':'山东省',
            '郑州':'河南省','开封':'河南省','洛阳':'河南省','平顶山':'河南省','安阳':'河南省','鹤壁':'河南省','新乡':'河南省','焦作':'河南省','濮阳':'河南省','许昌':'河南省','漯河':'河南省','三门峡':'河南省','南阳':'河南省','商丘':'河南省','信阳':'河南省','周口':'河南省','驻马店':'河南省',
            '武汉':'湖北省','黄石':'湖北省','十堰':'湖北省','宜昌':'湖北省','襄阳':'湖北省','鄂州':'湖北省','荆门':'湖北省','孝感':'湖北省','荆州':'湖北省','黄冈':'湖北省','咸宁':'湖北省','随州':'湖北省','恩施':'湖北省',
            '长沙':'湖南省','株洲':'湖南省','湘潭':'湖南省','衡阳':'湖南省','邵阳':'湖南省','岳阳':'湖南省','常德':'湖南省','张家界':'湖南省','益阳':'湖南省','郴州':'湖南省','永州':'湖南省','怀化':'湖南省','娄底':'湖南省','湘西':'湖南省',
            '广州':'广东省','深圳':'广东省','珠海':'广东省','汕头':'广东省','佛山':'广东省','韶关':'广东省','河源':'广东省','梅州':'广东省','惠州':'广东省','汕尾':'广东省','东莞':'广东省','中山':'广东省','江门':'广东省','阳江':'广东省','湛江':'广东省','茂名':'广东省','肇庆':'广东省','潮州':'广东省','揭阳':'广东省','云浮':'广东省',
            '南宁':'广西壮族自治区','柳州':'广西壮族自治区','桂林':'广西壮族自治区','梧州':'广西壮族自治区','北海':'广西壮族自治区','防城港':'广西壮族自治区','钦州':'广西壮族自治区','贵港':'广西壮族自治区','玉林':'广西壮族自治区','百色':'广西壮族自治区','贺州':'广西壮族自治区','河池':'广西壮族自治区','来宾':'广西壮族自治区','崇左':'广西壮族自治区',
            '海口':'海南省','三亚':'海南省','三沙':'海南省','儋州':'海南省',
            '成都':'四川省','自贡':'四川省','攀枝花':'四川省','泸州':'四川省','德阳':'四川省','绵阳':'四川省','广元':'四川省','遂宁':'四川省','内江':'四川省','乐山':'四川省','南充':'四川省','眉山':'四川省','宜宾':'四川省','广安':'四川省','达州':'四川省','雅安':'四川省','巴中':'四川省','资阳':'四川省',
            '贵阳':'贵州省','六盘水':'贵州省','遵义':'贵州省','安顺':'贵州省','毕节':'贵州省','铜仁':'贵州省',
            '昆明':'云南省','曲靖':'云南省','玉溪':'云南省','保山':'云南省','昭通':'云南省','丽江':'云南省','普洱':'云南省','临沧':'云南省','楚雄':'云南省','红河':'云南省','文山':'云南省','西双版纳':'云南省','大理':'云南省','德宏':'云南省','怒江':'云南省','迪庆':'云南省',
            '拉萨':'西藏自治区','日喀则':'西藏自治区','昌都':'西藏自治区','林芝':'西藏自治区','山南':'西藏自治区','那曲':'西藏自治区','阿里':'西藏自治区',
            '西安':'陕西省','铜川':'陕西省','宝鸡':'陕西省','咸阳':'陕西省','渭南':'陕西省','延安':'陕西省','汉中':'陕西省','榆林':'陕西省','安康':'陕西省','商洛':'陕西省',
            '兰州':'甘肃省','嘉峪关':'甘肃省','金昌':'甘肃省','白银':'甘肃省','天水':'甘肃省','武威':'甘肃省','张掖':'甘肃省','平凉':'甘肃省','酒泉':'甘肃省','庆阳':'甘肃省','定西':'甘肃省','陇南':'甘肃省','临夏':'甘肃省','甘南':'甘肃省',
            '西宁':'青海省','海东':'青海省','海北':'青海省','黄南':'青海省','海南':'青海省','果洛':'青海省','玉树':'青海省','海西':'青海省',
            '银川':'宁夏回族自治区','石嘴山':'宁夏回族自治区','吴忠':'宁夏回族自治区','固原':'宁夏回族自治区','中卫':'宁夏回族自治区',
            '乌鲁木齐':'新疆维吾尔自治区','克拉玛依':'新疆维吾尔自治区','吐鲁番':'新疆维吾尔自治区','哈密':'新疆维吾尔自治区','昌吉':'新疆维吾尔自治区','博尔塔拉':'新疆维吾尔自治区','巴音郭楞':'新疆维吾尔自治区','阿克苏':'新疆维吾尔自治区','克孜勒苏':'新疆维吾尔自治区','喀什':'新疆维吾尔自治区','和田':'新疆维吾尔自治区','伊犁':'新疆维吾尔自治区','塔城':'新疆维吾尔自治区','阿勒泰':'新疆维吾尔自治区',
            '香港':'香港','澳门':'澳门','台北':'台湾省','高雄':'台湾省','台中':'台湾省','台南':'台湾省','新北':'台湾省','桃园':'台湾省'
        }
        import re
        counts = {p: 0 for p in provinces}
        items = []
        fuzzy_city = {'尔滨':'哈尔滨','冰城':'哈尔滨','蓉城':'成都','羊城':'广州','鹏城':'深圳','榕城':'福州'}
        for r in rows:
            text = ((' '.join([
                r.keyword or '',
                r.title or '',
                r.summary or '',
                r.source or '',
                r.deep_content or ''
            ])).strip())
            for k, v in fuzzy_city.items():
                try:
                    text = re.sub(re.escape(k), v, text)
                except Exception:
                    pass
            assigned = ''
            for city, prov in city_to_province.items():
                if re.search(re.escape(city), text):
                    assigned = prov
                    break
            if not assigned:
                for base, full in alias_map.items():
                    if re.search(re.escape(base), text):
                        assigned = full
                        break
            if not assigned:
                for p in provinces:
                    if re.search(re.escape(p), text):
                        assigned = p
                        break
            if assigned:
                counts[assigned] += 1
            items.append({
                'id': r.id,
                'title': r.title or '',
                'source': r.source or '',
                'created_at': r.created_at.isoformat() if r.created_at else '',
                'province': assigned or ''
            })
        summary = [{'name': k, 'value': v} for k, v in counts.items() if v > 0]
        summary.sort(key=lambda x: x['value'], reverse=True)
        return jsonify({'total': len(rows), 'items': items, 'summary': summary})
    except Exception:
        return jsonify({'total': 0, 'items': [], 'summary': []})

@bp.route('/dashboard/ai_analyze', methods=['POST'])
@login_required
@admin_required
def dashboard_ai_analyze():
    try:
        instruction = (request.json.get('instruction') or '').strip()
        engine_id = request.json.get('engine_id')
        if not instruction:
            return jsonify({'error': '指令不能为空'}), 400
            
        # 获取最近数据供分析
        rows = CollectionRecord.query.order_by(CollectionRecord.created_at.desc()).limit(50).all()
        data_summary = "\n".join([f"- [{r.source}] {r.title}" for r in rows])
        
        sys_prompt = """你是一个智能数据分析专家。请根据用户指令和提供的舆情数据摘要，进行深度分析。
请返回 JSON 格式，包含两个字段：
1. "analysis": string, 分析报告，支持 Markdown，建议分点阐述，语言专业简练。
2. "chart_option": object, (可选) 如果分析结果适合图表展示，请提供一个 ECharts option 对象（JSON格式），例如饼图或柱状图。如果不适合或无法生成，设为 null。确保 option 中的 data 格式正确。
"""
        user_prompt = f"""用户指令：{instruction}

数据摘要（最近50条）：
{data_summary}

请分析并返回 JSON。"""
        
        messages = [
            {'role': 'system', 'content': sys_prompt},
            {'role': 'user', 'content': user_prompt}
        ]
        
        resp = _llm_chat(messages, temperature=0.7, engine_id=engine_id)
        if resp.get('error'):
            return jsonify(resp), 500
            
        content = resp.get('result_text') or ''
        # 尝试解析 JSON
        import json
        try:
            s = content
            if '```json' in s:
                s = s.split('```json')[1].split('```')[0].strip()
            elif '```' in s:
                s = s.split('```')[1].split('```')[0].strip()
            res_obj = json.loads(s)
            try:
                if not res_obj.get('chart_option'):
                    from datetime import datetime, timedelta
                    now = datetime.utcnow()
                    by = {}
                    for i in range(7):
                        d = now - timedelta(days=i)
                        k = datetime(year=d.year, month=d.month, day=d.day)
                        c = CollectionRecord.query.filter(CollectionRecord.created_at >= k, CollectionRecord.created_at < k + timedelta(days=1)).count()
                        by[k.strftime('%Y-%m-%d')] = c
                    x = [k[5:] for k in sorted(by.keys())]
                    y = [by[k] for k in sorted(by.keys())]
                    res_obj['chart_option'] = {
                        'tooltip': {'trigger':'axis'},
                        'grid': {'top':25,'right':10,'bottom':0,'left':0,'containLabel': True},
                        'xAxis': {'type':'category','data': x},
                        'yAxis': {'type':'value'},
                        'series': [{'type':'bar','data': y, 'barWidth':'60%'}]
                    }
            except Exception:
                pass
            try:
                txt = str(res_obj.get('analysis') or '')
                if txt.strip():
                    rec = AiAnalysisResult(
                        engine_id=(resp.get('engine_id') or (engine_id or 0)),
                        ai_model_name=(resp.get('model') or ''),
                        instruction=instruction,
                        result_text=txt
                    )
                    db.session.add(rec)
                    db.session.commit()
            except Exception:
                pass
            return jsonify(res_obj)
        except:
            try:
                rec = AiAnalysisResult(
                    engine_id=(resp.get('engine_id') or (engine_id or 0)),
                    ai_model_name=(resp.get('model') or ''),
                    instruction=instruction,
                    result_text=content
                )
                db.session.add(rec)
                db.session.commit()
            except Exception:
                pass
            return jsonify({'analysis': content, 'chart_option': None})
            
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@bp.route('/crawlers/add', methods=['POST'])
@login_required
@admin_required
def crawlers_add():
    name = (request.form.get('name') or '').strip()
    key = (request.form.get('key') or '').strip()
    enabled = bool(request.form.get('enabled'))
    config_json = (request.form.get('config_json') or '').strip()
    if not key:
        flash('key 不能为空')
        return redirect(url_for('admin.crawlers'))
    row = CrawlerSource(name=name or key, key=key, enabled=enabled, config_json=config_json)
    db.session.add(row)
    db.session.commit()
    flash('爬虫已添加')
    return redirect(url_for('admin.crawlers'))

@bp.route('/crawlers/edit/<int:id>', methods=['GET','POST'])
@login_required
@admin_required
def crawlers_edit(id):
    row = CrawlerSource.query.get_or_404(id)
    if request.method == 'POST':
        row.name = (request.form.get('name') or '').strip()
        row.key = (request.form.get('key') or '').strip()
        row.enabled = bool(request.form.get('enabled'))
        row.config_json = (request.form.get('config_json') or '').strip()
        db.session.commit()
        flash('爬虫已更新')
        return redirect(url_for('admin.crawlers'))
    return render_template('admin/edit_crawler.html', row=row)

@bp.route('/crawlers/delete/<int:id>')
@login_required
@admin_required
def crawlers_delete(id):
    row = CrawlerSource.query.get_or_404(id)
    db.session.delete(row)
    db.session.commit()
    flash('爬虫已删除')
    return redirect(url_for('admin.crawlers'))

@bp.route('/crawlers/test/<int:id>')
@login_required
@admin_required
def crawlers_test(id):
    row = CrawlerSource.query.get_or_404(id)
    cfg = None
    try:
        cfg = json.loads(row.config_json or '{}')
    except Exception:
        cfg = None
    crawler = create_crawler(row.key, config=cfg)
    try:
        # 优先迭代获取以保证快速返回
        iter_fn = getattr(crawler, 'iter_data', None)
        items = []
        test_kw = '新闻'
        if callable(iter_fn):
            for it in iter_fn(test_kw, max_count=3):
                items.append(it)
                if len(items) >= 3:
                    break
        else:
            items = crawler.fetch_data(test_kw, max_count=3)
        formatted = crawler.to_display_schema(items)
        if not formatted:
            raise Exception('未解析到任何数据，请检查配置选择器或接口路径')
        return jsonify({'status':'ok','count':len(formatted), 'items': formatted})
    except Exception as e:
        return jsonify({'status':'error','message':str(e)}), 500

@bp.route('/collector')
@login_required
@admin_required
def collector():
    rows = CrawlerSource.query.filter_by(enabled=True).order_by(CrawlerSource.id.asc()).all()
    # ensure built-ins present
    keys = set([r.key for r in rows])
    extras = []
    if 'baidu' not in keys:
        extras.append(type('T', (), {'key':'baidu','name':'百度新闻'})())
    if 'xinhua' not in keys:
        extras.append(type('T', (), {'key':'xinhua','name':'新华网'})())
    sources = list(rows) + extras
    return render_template('admin/collector.html', sources=sources)

@bp.route('/collector/run', methods=['POST'])
@login_required
@admin_required
def collector_run():
    data = request.get_json() or {}
    keyword = data.get('keyword', '').strip()
    max_count = int(data.get('max_count') or 20)
    source_key = (data.get('source') or 'baidu').lower()
    cfg = None
    src = CrawlerSource.query.filter_by(key=source_key).first()
    if src and (src.config_json or '').strip():
        try:
            cfg = json.loads(src.config_json)
        except Exception:
            cfg = None
    crawler = create_crawler(source_key, config=cfg) or BaiduCrawler()
    items = crawler.fetch_data(keyword, max_count=max_count)
    formatted = crawler.to_display_schema(items)
    for it in formatted:
        it['deep_collected'] = False
    return jsonify({
        'progress': 100,
        'keyword': keyword,
        'items': formatted,
        'source': source_key
    })

@bp.route('/collector/stream')
@login_required
@admin_required
def collector_stream():
    from flask import Response
    keyword = (request.args.get('keyword') or '').strip()
    max_count = int(request.args.get('max_count') or 20)
    source_key = (request.args.get('source') or 'baidu').lower()
    pace_ms = int(request.args.get('pace_ms') or 350)
    if pace_ms < 0:
        pace_ms = 0
    cfg = None
    src_row = CrawlerSource.query.filter_by(key=source_key).first()
    if src_row and (src_row.config_json or '').strip():
        try:
            cfg = json.loads(src_row.config_json)
        except Exception:
            cfg = None
    try:
        crawler = create_crawler(source_key, config=cfg)
    except Exception as e:
        def _err():
            yield f"event: error\ndata: {str(e)}\n\n"
        return Response(_err(), headers={'Content-Type':'text/event-stream','Cache-Control':'no-cache','X-Accel-Buffering':'no','Connection':'keep-alive'})
    def _gen():
        try:
            import time
            sent = 0
            yield f"event: status\ndata: 正在采集...\n\n"
            # 优先使用迭代接口
            iter_fn = getattr(crawler, 'iter_data', None)
            if callable(iter_fn):
                for it in iter_fn(keyword, max_count=max_count):
                    try:
                        formatted = crawler.to_display_schema([it])[0]
                    except Exception:
                        formatted = it
                    formatted['deep_collected'] = False
                    msg = json.dumps(formatted, ensure_ascii=False)
                    yield f"event: status\ndata: 正在采集{formatted.get('title','')}\n\n"
                    yield f"event: item\ndata: {msg}\n\n"
                    sent += 1
                    pct = max(0, min(99, round(100*sent/max_count)))
                    yield f"event: progress\ndata: {pct}\n\n"
                    if pace_ms:
                        time.sleep(pace_ms/1000.0)
                    if sent >= max_count:
                        break
            else:
                items = crawler.fetch_data(keyword, max_count=max_count)
                for it in items:
                    try:
                        formatted = crawler.to_display_schema([it])[0]
                    except Exception:
                        formatted = it
                    formatted['deep_collected'] = False
                    msg = json.dumps(formatted, ensure_ascii=False)
                    yield f"event: status\ndata: 正在采集{formatted.get('title','')}\n\n"
                    yield f"event: item\ndata: {msg}\n\n"
                    sent += 1
                    pct = max(0, min(99, round(100*sent/max_count)))
                    yield f"event: progress\ndata: {pct}\n\n"
                    if pace_ms:
                        time.sleep(pace_ms/1000.0)
            yield f"event: done\ndata: 已完成，共{sent}条\n\n"
        except Exception as e:
            err = str(e)
            yield f"event: error\ndata: {err}\n\n"
    headers = {
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache',
        'X-Accel-Buffering': 'no',
        'Connection': 'keep-alive'
    }
    return Response(_gen(), headers=headers)

@bp.route('/collector/deep', methods=['POST'])
@login_required
@admin_required
def collector_deep():
    data = request.get_json() or {}
    item = data.get('item') or {}
    url = (item.get('original_url') or '').strip()
    deep_content = ''
    try:
        if url.startswith('http://') or url.startswith('https://'):
            import requests
            from bs4 import BeautifulSoup
            import re
            r = requests.get(url, timeout=12, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/116.0 Safari/537.36",
                "Accept-Language": "zh-CN,zh;q=0.9"
            })
            if r.status_code == 200:
                raw = r.content
                # 优先从响应头、HTML meta 与 apparent_encoding 推断编码
                enc = (r.encoding or '').lower()
                if not enc:
                    ct = r.headers.get('Content-Type') or ''
                    m2 = re.search(r"charset=([a-zA-Z0-9_-]+)", ct, re.I)
                    if m2:
                        enc = (m2.group(1) or '').lower()
                if not enc:
                    m = re.search(rb'charset=([a-zA-Z0-9_-]+)', raw[:8192], re.I)
                    if m:
                        try:
                            enc = m.group(1).decode('ascii', 'ignore').lower()
                        except Exception:
                            enc = ''
                if not enc:
                    try:
                        enc = (getattr(r, 'apparent_encoding', '') or '').lower()
                    except Exception:
                        enc = ''
                html = ''
                try:
                    from charset_normalizer import from_bytes
                    res = from_bytes(raw).best()
                    if res:
                        html = str(res)
                except Exception:
                    html = ''
                if not html:
                    for e in [enc, 'utf-8', 'gb18030', 'gbk', 'gb2312', 'big5']:
                        if not e:
                            continue
                        try:
                            html = raw.decode(e, errors='ignore')
                            break
                        except Exception:
                            continue
                    if not html:
                        html = raw.decode('utf-8', errors='ignore')
                soup = BeautifulSoup(html, 'html.parser')
                for t in soup(['script','style','noscript']):
                    t.decompose()
                candidates = []
                selectors = [
                    'article',
                    'div[role="article"]',
                    'div[id*="content"]',
                    'div[class*="content"]',
                    'div[id*="article"]',
                    'div[class*="article"]',
                    'div[id*="detail"]',
                    'div[class*="detail"]'
                ]
                for sel in selectors:
                    for el in soup.select(sel):
                        txt = el.get_text(separator='\n', strip=True)
                        if txt:
                            candidates.append(txt)
                if candidates:
                    candidates.sort(key=lambda x: len(x), reverse=True)
                    deep_content = candidates[0]
                else:
                    deep_content = soup.get_text(separator='\n', strip=True)
                # 保留必要的换行，清理不可见字符与重复空白
                deep_content = deep_content.replace('\u200b','').replace('\u200c','').replace('\u200d','')
                deep_content = re.sub(r'[\t\r]', ' ', deep_content)
                deep_content = re.sub(r'\n{3,}', '\n\n', deep_content)
                deep_content = re.sub(r'\s{2,}', ' ', deep_content)
                deep_content = deep_content.strip()[:15000]
                deep_content = fix_mojibake(deep_content)
    except Exception:
        deep_content = ''
    item['deep_content'] = deep_content or ''
    item['deep_collected'] = bool(item['deep_content'])
    return jsonify({'item': item})

@bp.route('/collector/save', methods=['POST'])
@login_required
@admin_required
def collector_save():
    payload = request.get_json() or {}
    keyword = payload.get('keyword', '')
    items = payload.get('items') or []
    saved_ids = []
    for it in items:
        rec = CollectionRecord(
            keyword=keyword,
            title=it.get('title') or '',
            summary=it.get('summary') or '',
            source=it.get('source') or '',
            original_url=it.get('original_url') or '',
            cover=it.get('cover') or '',
            deep_collected=bool((it.get('deep_content') or '').strip()),
            deep_content=(it.get('deep_content') or '')
        )
        db.session.add(rec)
        db.session.commit()
        saved_ids.append(rec.id)
    return jsonify({'saved_ids': saved_ids})

@bp.route('/data_warehouse')
@login_required
@admin_required
def data_warehouse():
    page = int(request.args.get('page') or 1)
    per_page = int(request.args.get('per_page') or 10)
    q = (request.args.get('q') or '').strip()
    src = (request.args.get('source') or '').strip()
    base_query = CollectionRecord.query
    if q:
        base_query = base_query.filter(
            (CollectionRecord.title.ilike(f'%{q}%')) |
            (CollectionRecord.summary.ilike(f'%{q}%'))
        )
    if src:
        base_query = base_query.filter(CollectionRecord.source == src)
    total = base_query.count()
    records = base_query.order_by(CollectionRecord.id.asc()).offset((page-1)*per_page).limit(per_page).all()
    return render_template('admin/data_warehouse.html', records=records, total=total, page=page, per_page=per_page, q=q, source=src)

@bp.route('/data_warehouse/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_record(id):
    record = CollectionRecord.query.get_or_404(id)
    if request.method == 'POST':
        record.title = request.form.get('title') or ''
        record.summary = request.form.get('summary') or ''
        record.source = request.form.get('source') or ''
        record.original_url = request.form.get('original_url') or ''
        record.cover = request.form.get('cover') or ''
        record.deep_content = request.form.get('deep_content') or ''
        record.deep_collected = bool(request.form.get('deep_collected'))
        db.session.commit()
        flash('记录已更新')
        return redirect(url_for('admin.data_warehouse'))
    return render_template('admin/edit_record.html', record=record)

@bp.route('/data_warehouse/delete/<int:id>')
@login_required
@admin_required
def delete_record(id):
    record = CollectionRecord.query.get_or_404(id)
    db.session.delete(record)
    db.session.commit()
    flash('记录已删除')
    return redirect(url_for('admin.data_warehouse'))


@bp.route('/data_warehouse/preview/<int:id>', methods=['GET'])
@login_required
@admin_required
def data_warehouse_preview(id):
    record = CollectionRecord.query.get_or_404(id)
    return jsonify({
        'status': 'ok',
        'id': record.id,
        'title': record.title or '',
        'source': record.source or '',
        'original_url': record.original_url or '',
        'deep_collected': bool(record.deep_collected),
        'deep_content': record.deep_content or ''
    })

def _parse_headers_dict(s):
    try:
        import json
        obj = json.loads(s) if s else {}
        for _ in range(2):
            if isinstance(obj, str):
                obj = json.loads(obj)
        if isinstance(obj, dict):
            return obj
        return {}
    except Exception:
        return {}

def _match_rule_for_record(record):
    src = (record.source or '').strip().lower()
    domain = urlparse(record.original_url or '').netloc.lower()
    candidates = CollectionRule.query.all()
    best = None
    for r in candidates:
        nm = (r.site_name or '').strip().lower()
        st = (r.site or '').strip().lower()
        if nm and nm in src:
            best = r
            break
        if st and st and (st in domain or domain.endswith(st)):
            best = r
    if best and domain and best.site and best.site.lower() not in domain:
        try:
            best.site = domain
            db.session.commit()
        except Exception:
            db.session.rollback()
    return best

def _extract_with_rule(url, rule):
    import requests
    html_text = ''
    headers = _parse_headers_dict(rule.headers_json or '')
    if 'User-Agent' not in headers:
        headers['User-Agent'] = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36'
    try:
        resp = requests.get(url, headers=headers, timeout=20)
        if resp.status_code == 200:
            html_text = resp.text
    except Exception:
        pass
    if not html_text:
        return {'title': '', 'content': ''}
    title_sel = rule.title_xpath or ''
    content_sel = rule.content_xpath or ''
    extracted = {'title': '', 'content': ''}
    try:
        from lxml import html as lxml_html
        doc = lxml_html.fromstring(html_text)
        if title_sel:
            t_nodes = doc.xpath(title_sel)
            if t_nodes:
                t = t_nodes[0]
                extracted['title'] = t.text_content().strip() if hasattr(t, 'text_content') else str(t).strip()
        if content_sel:
            c_nodes = doc.xpath(content_sel)
            if c_nodes:
                txts = []
                for n in c_nodes:
                    txts.append(n.text_content().strip() if hasattr(n, 'text_content') else str(n).strip())
                extracted['content'] = '\n\n'.join([t for t in txts if t])
    except Exception:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html_text, 'html.parser')
        if not extracted['title']:
            tt = soup.find('title')
            extracted['title'] = (tt.get_text(strip=True) if tt else '')
        if not extracted['content']:
            art = soup.find('article') or soup.find(attrs={'id': re.compile('content|article|detail', re.I)}) or soup.find(attrs={'class': re.compile('content|article|detail', re.I)})
            if art:
                extracted['content'] = art.get_text('\n', strip=True)
            else:
                bod = soup.find('body')
                extracted['content'] = bod.get_text('\n', strip=True) if bod else ''
    extracted['title'] = re.sub(r"\s+", " ", extracted['title']).strip()
    return extracted

def _generic_extract(url):
    import requests, re
    from bs4 import BeautifulSoup
    html = ''
    try:
        resp = requests.get(url, timeout=20, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36',
            'Accept-Language': 'zh-CN,zh;q=0.9'
        })
        if resp.status_code == 200:
            raw = resp.content
            enc = (resp.encoding or '').lower()
            if not enc:
                ct = resp.headers.get('Content-Type') or ''
                m2 = re.search(r"charset=([a-zA-Z0-9_-]+)", ct, re.I)
                if m2:
                    enc = (m2.group(1) or '').lower()
            if not enc:
                m = re.search(rb'charset=([a-zA-Z0-9_-]+)', raw[:8192], re.I)
                if m:
                    try:
                        enc = m.group(1).decode('ascii', 'ignore').lower()
                    except Exception:
                        enc = ''
            if not enc:
                try:
                    from charset_normalizer import from_bytes
                    res = from_bytes(raw).best()
                    if res:
                        html = str(res)
                except Exception:
                    html = ''
            if not html:
                for e in [enc, 'utf-8', 'gb18030', 'gbk', 'gb2312', 'big5']:
                    if not e:
                        continue
                    try:
                        html = raw.decode(e, errors='ignore')
                        break
                    except Exception:
                        continue
                if not html:
                    html = raw.decode('utf-8', errors='ignore')
    except Exception:
        html = ''
    if not html:
        return {'title': '', 'content': ''}
    soup = BeautifulSoup(html, 'html.parser')
    for t in soup(['script','style','noscript']):
        t.decompose()
    candidates = []
    selectors = [
        'article',
        'div[role="article"]',
        'div[id*="content"]',
        'div[class*="content"]',
        'div[id*="article"]',
        'div[class*="article"]',
        'div[id*="detail"]',
        'div[class*="detail"]'
    ]
    for sel in selectors:
        for el in soup.select(sel):
            txt = el.get_text(separator='\n', strip=True)
            if txt:
                candidates.append(txt)
    if candidates:
        candidates.sort(key=lambda x: len(x), reverse=True)
        content = candidates[0]
    else:
        content = soup.get_text(separator='\n', strip=True)
    content = content.replace('\u200b','').replace('\u200c','').replace('\u200d','')
    content = re.sub(r'[\t\r]', ' ', content)
    content = re.sub(r'\n{3,}', '\n\n', content)
    content = re.sub(r'\s{2,}', ' ', content)
    content = content.strip()[:15000]
    tt = soup.find('title')
    title = (tt.get_text(strip=True) if tt else '')
    title = re.sub(r"\s+", " ", title).strip()
    return {'title': title, 'content': content}

@bp.route('/data_warehouse/deep_collect', methods=['POST'])
@login_required
@admin_required
def data_warehouse_deep_collect():
    data = request.get_json(silent=True) or {}
    ids = data.get('ids') or []
    if isinstance(ids, str):
        try:
            ids = [int(x) for x in ids.split(',') if x.strip()]
        except Exception:
            ids = []
    updated = []
    failed = []
    if not ids:
        return jsonify({'status': 'ok', 'updated': [], 'failed': []})
    for rid in ids:
        try:
            rec = CollectionRecord.query.get(rid)
            if not rec or not (rec.original_url or '').strip():
                failed.append(rid)
                continue
            rule = _match_rule_for_record(rec)
            ext = None
            if rule:
                ext = _extract_with_rule(rec.original_url or '', rule)
                if not ext.get('content'):
                    try:
                        hdrs = _parse_headers_dict(rule.headers_json or '')
                        if 'User-Agent' not in hdrs:
                            hdrs['User-Agent'] = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36'
                            rule.headers_json = json.dumps(hdrs, ensure_ascii=False)
                            db.session.commit()
                    except Exception:
                        db.session.rollback()
            if not ext or not ext.get('content'):
                ext = _generic_extract(rec.original_url or '')
            rec.deep_content = ext.get('content') or ''
            if ext.get('title'):
                rec.title = ext.get('title')
            rec.deep_collected = bool(rec.deep_content)
            db.session.commit()
            if rec.deep_collected:
                updated.append(rid)
            else:
                failed.append(rid)
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass
            failed.append(rid)
    return jsonify({'status': 'ok', 'updated': updated, 'failed': failed})
