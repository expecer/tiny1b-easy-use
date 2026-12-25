"""Characterise recordings, create a true-time silent MP4 and identical-scale comparison."""
import argparse
import csv
import json
import subprocess
import time
from collections import Counter
from pathlib import Path
import numpy as np
from .qt_binding import C, Q, G, QImage, QPainter, QFont, QColor, QLinearGradient, QPen, Qt, QRect
QFontDatabase=G.QFontDatabase
QApplication=Q.QApplication
from .analysis import EmissivityModel, display_dims, fmt_temp, sensor_rect_to_view, sensor_to_view_pt, to_unit, transform_rgb
from . import ROOT
from .thermal import Sequence, Enhance, state, palette, matrix, deg
from tiny1b._uvc import FLAGS


def fonts():
    if not QFontDatabase.families():
        for f in ('msyh.ttc','msyhbd.ttc','segoeui.ttf','segoeuib.ttf'):
            QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+f)


def frame_image(y, lut):
    rgb = lut[y]
    return QImage(rgb.data, rgb.shape[1],rgb.shape[0],rgb.strides[0],QImage.Format.Format_RGB888).copy()


def compare(s, index, path):
    enh = Enhance()
    for i in range(index-3,index):
        enh.history.append(deg(s.frames[i,1]))
    a = deg(s.frames[index,1])
    out = QImage(1624,1000,QImage.Format.Format_RGB32)
    out.fill(QColor('#edf2f8'))
    p = QPainter(out)
    def label(x,y,text,size,bold=False):
        f = QFont('Microsoft YaHei')
        f.setPixelSize(size)
        f.setBold(bold)
        p.setFont(f)
        p.setPen(QColor('#152e49'))
        p.drawText(x,y,text)
    label(28,43,'Tiny1-B    /    笔记本热源     ·     同帧显示对照',26,True)
    label(28,79,f'第 {index+1} 帧     {s.ts[index]:.3f} s     ·     铁红     20 – 42 °C     ·     测温矩阵 256 × 192     ·     下排为同一局部放大',19)
    lut = palette('铁红')
    for k,m in enumerate(['原始','双三次','自适应']):
        x = 24+k*534
        y,msg = enh.render(a,20,42,m)
        im = frame_image(y,lut)
        label(x,128,['01   原始像素','02   双三次 4×','03   自适应  /  '+msg][k],21,True)
        f = im.width()//256
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, k!=0)
        p.drawImage(QRect(x,148,512,384),im)
        p.setPen(Qt.GlobalColor.white)
        p.drawRect(x+192,148+164,128,96)
        p.drawImage(QRect(x,550,512,384),im.copy(96*f,82*f,64*f,48*f))
    label(24,975,'框内取自原始 64 × 48 像素区域   /   显示增强不参与温度计算',18)
    p.end()
    assert out.save(str(path))


def analyse(s, path):
    start = None
    records = []
    old = None
    for i, t in enumerate(s.ts):
        data = s.read(i)
        flag = state(data,old,t-s.ts[i-1])
        old = data
        if flag not in ('正常','间断后'):
            if start is None:
                start,kind = i,flag
        elif start is not None:
            records.append((kind,start+1,i-start,s.ts[max(start-1,0)],t,t-s.ts[max(start-1,0)]))
            start = None
    if start is not None:
        records.append((kind,start+1,s.n-start,s.ts[max(start-1,0)],'',''))
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['状态','起始帧(从1)','帧数','上次更新(s)','恢复(s)','更新间隔(s)'])
        writer.writerows(records)
    print(s.path.name,records)


def export(s,path,lo=20.,hi=42.,name='铁红',overlay=None):
    if path.exists():
        raise FileExistsError(path)
    if not lo<hi:
        raise ValueError('温区无效')
    proc = subprocess.Popen(['ffmpeg','-v','error','-n','-f','rawvideo','-pix_fmt','rgb24',
        '-s','1024x768','-r','25','-i','pipe:0','-an','-c:v','libx264','-threads','3',
        '-preset','veryfast','-crf','17','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],
        stdin=subprocess.PIPE,creationflags=FLAGS)
    lut=palette(name)
    enh=Enhance()
    prev=None
    latest=None
    latest_a=None
    lastgood=-1
    count=Counter()
    perf=[]
    written=0
    rot=int(overlay.get('rot',0)) if overlay else 0
    flip_h=bool(overlay.get('flip_h',False)) if overlay else False
    flip_v=bool(overlay.get('flip_v',False)) if overlay else False
    unit=overlay.get('unit','°C') if overlay else '°C'
    eps=float(overlay.get('emissivity',1.0)) if overlay else 1.0
    base_eps=float(overlay.get('base_emissivity',1.0)) if overlay else 1.0
    refl_c=float(overlay.get('refl_c',25.0)) if overlay else 25.0
    try:
        for i,t in enumerate(s.ts):
            data=s.read(i)
            flag=state(data,prev,t-s.ts[i-1])
            prev=data
            if flag!='正常':
                enh.history.clear()
            if flag in ('正常','间断后'):
                a=deg(matrix(data))
                if overlay:
                    a=EmissivityModel.convert_array(a,base_eps,eps,refl_c)
                before=time.perf_counter()
                y,msg=enh.render(a,lo,hi,'自适应')
                perf.append((time.perf_counter()-before)*1e3)
                count[msg]+=1
                enh.history.append(a)
                rgb=lut[y]
                if overlay:
                    rgb=transform_rgb(rgb,rot,flip_h,flip_v)
                latest=QImage(rgb.data,rgb.shape[1],rgb.shape[0],rgb.strides[0],QImage.Format.Format_RGB888).copy()
                latest_a=a
                lastgood=t
            end=s.ts[i+1] if i+1<s.n else t+.04
            while written/25 < end:
                tick=written/25
                if latest is None:
                    img=QImage(1024,768,QImage.Format.Format_RGB888)
                    img.fill(QColor('#122236'))
                    status='等待有效温度帧'
                elif not overlay:
                    img=latest.copy()
                    status=msg if tick-lastgood<.10 and flag in ('正常','间断后') else f'画面保持    {tick-lastgood:.2f} s 未更新'
                else:
                    img=QImage(1024,768,QImage.Format.Format_RGB888)
                    img.fill(QColor('#151720'))
                    p=QPainter(img)
                    p.setRenderHint(QPainter.RenderHint.Antialiasing)
                    dw,dh=display_dims(rot)
                    img_w=912 if dw>=dh else 540
                    img_h=684 if dw>=dh else 720
                    ox=(928-img_w)//2
                    oy=(720-img_h)//2
                    p.drawImage(QRect(ox,oy,img_w,img_h),latest)
                    # Draw colorbar
                    sx,sy,sw,sh=946,32,20,656
                    grad=QLinearGradient(sx,sy+sh,sx,sy)
                    for si,scol in enumerate(lut[::max(1,len(lut)//8)]):
                        grad.setColorAt(si/max(1,len(lut[::max(1,len(lut)//8)])-1),QColor(int(scol[0]),int(scol[1]),int(scol[2])))
                    p.setPen(QPen(QColor('#a0a0ad'),1))
                    p.setBrush(grad)
                    p.drawRect(sx,sy,sw,sh)
                    cf=QFont('Segoe UI');cf.setPixelSize(16);p.setFont(cf)
                    p.setPen(Qt.GlobalColor.white)
                    p.drawText(sx,sy-8,unit)
                    p.drawText(sx+26,sy+14,f'{to_unit(hi,unit):.1f}')
                    p.drawText(sx+26,sy+sh,f'{to_unit(lo,unit):.1f}')
                    # Draw ROIs / Lines / Spots
                    def _map(sx_p,sy_p):
                        vx,vy=sensor_to_view_pt(sx_p+0.5,sy_p+0.5,rot,flip_h,flip_v)
                        return ox+vx*img_w/dw, oy+vy*img_h/dh
                    for ritem in overlay.get('rois',[]):
                        vx0,vy0,vx1,vy1=sensor_rect_to_view(*ritem['rect'],rot,flip_h,flip_v)
                        rr=C.QRectF(ox+vx0*img_w/dw,oy+vy0*img_h/dh,(vx1-vx0)*img_w/dw,(vy1-vy0)*img_h/dh)
                        p.setPen(QPen(QColor(ritem.get('color','#52e5d4')),2,Qt.PenStyle.DashLine))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawRect(rr)
                    for litem in overlay.get('lines',[]):
                        ax,ay=_map(litem['coords'][0],litem['coords'][1])
                        bx,by=_map(litem['coords'][2],litem['coords'][3])
                        p.setPen(QPen(QColor(litem.get('color','#ffd452')),2))
                        p.drawLine(C.QPointF(ax,ay),C.QPointF(bx,by))
                    marks=[]
                    if latest_a is not None:
                        if overlay.get('high',True):
                            hy,hx=divmod(int(np.argmax(latest_a)),latest_a.shape[1])
                            marks.append(('H',hx,hy,float(latest_a[hy,hx]),'#ff6271'))
                        if overlay.get('low',True):
                            ly,lx=divmod(int(np.argmin(latest_a)),latest_a.shape[1])
                            marks.append(('L',lx,ly,float(latest_a[ly,lx]),'#44ffff'))
                        for pk,(px,py) in overlay.get('points',{}).items():
                            marks.append((pk,px,py,float(latest_a[py,px]),'#ffffff'))
                    tf=QFont('Segoe UI');tf.setPixelSize(14);p.setFont(tf)
                    for mk,mx,my,mv,mc in marks:
                        wx,wy=_map(mx,my)
                        p.setPen(QPen(QColor(mc),2))
                        p.drawLine(int(wx-7),int(wy),int(wx+7),int(wy))
                        p.drawLine(int(wx),int(wy-7),int(wx),int(wy+7))
                        txt=f"{mk} {fmt_temp(mv,unit)}" if overlay.get('show_tag_values') else mk
                        p.fillRect(int(wx+9),int(wy-20),max(28,len(txt)*9+8),20,QColor(17,14,22,210))
                        p.setPen(Qt.GlobalColor.white)
                        p.drawText(int(wx+13),int(wy-5),txt)
                    p.end()
                    status=msg if tick-lastgood<.10 and flag in ('正常','间断后') else f'画面保持    {tick-lastgood:.2f} s 未更新'
                p=QPainter(img)
                p.fillRect(0,720,1024,48,QColor(10,20,32,225))
                font=QFont('Microsoft YaHei')
                font.setPixelSize(21)
                p.setFont(font)
                p.setPen(Qt.GlobalColor.white)
                p.drawText(20,752,f'Tiny1-B     {tick:06.2f} s     /     {name}   {to_unit(lo,unit):g} – {to_unit(hi,unit):g} {unit}       ·       '+status)
                p.end()
                pixels=img.constBits()
                if hasattr(pixels,'setsize'):
                    pixels.setsize(img.sizeInBytes())
                proc.stdin.write(pixels)
                written+=1
    finally:
        proc.stdin.close()
        rc=proc.wait()
    if rc:
        raise RuntimeError('视频导出失败')
    print('frames',written,count,'p50 p95 ms',np.percentile(perf[1:],[50,95]) if len(perf)>1 else '-')


def cli(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('raw', type=Path)
    ap.add_argument('--video', action='store_true')
    ap.add_argument('--output', type=Path)
    ap.add_argument('--bounds', nargs=2, type=float, default=[20, 42])
    ap.add_argument('--palette', default='铁红')
    ap.add_argument('--compare', type=int)
    ap.add_argument('--overlay-json', type=Path)
    args = ap.parse_args(argv)
    app = QApplication.instance() or QApplication(['report', '-platform', 'offscreen'])
    fonts()
    seq = Sequence(args.raw)
    if not args.output:
        analyse(seq, args.raw.with_suffix('.events.csv'))
    if args.compare:
        compare(seq, args.compare - 1, args.raw.with_suffix('.png'))
    if args.video or args.output:
        ov = json.loads(args.overlay_json.read_text(encoding='utf-8')) if args.overlay_json else None
        export(seq, args.output or args.raw.with_suffix('.mp4'), *args.bounds, args.palette, overlay=ov)
    return 0


if __name__ == '__main__':
    raise SystemExit(cli())
