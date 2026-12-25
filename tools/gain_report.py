"""Render a fixed-target gain log. No USB, network or camera access."""
from pathlib import Path
import argparse
import json
from statistics import median
from workbench.qt_binding import Q,Qt,QRect,QColor,QFont,QImage,QPainter,QPen
QApplication=Q.QApplication
from workbench.report import fonts
from tiny1b._gain import check_return


def read_log(path):
    buf = Path(path).read_bytes()
    text = buf.decode('utf-16' if buf.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig')
    return [json.loads(line) for line in text.splitlines() if line.startswith('{')]


def analyze(events):
    starts = {e['phase']:e['t'] for e in events if e['event']=='begin'}
    tracks = {}
    for e in events:
        if e['event']!='samples':
            continue
        section = e['phase']
        rows = [[r[0]+starts[section],*r[1:]] for r in e['rows']]
        tracks[section] = rows
    return tracks


def tail(rows):
    last = [r for r in rows if r[0]>=rows[-1][0]-5]
    return [round(median(col),3) for col in list(zip(*last))[1:]]


def render(events, tracks, path):
    app = QApplication.instance() or QApplication(['report','-platform','offscreen'])
    fonts()
    out = QImage(1420,676,QImage.Format.Format_RGB32)
    out.fill(QColor('white'))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    navy, gray, blue, amber = '#162f4f','#516681','#145eda','#b25113'
    def label(x,y,s,size=18,color=gray,bold=False,center=False):
        f=QFont('Microsoft YaHei')
        f.setPixelSize(size)
        f.setBold(bold)
        p.setPen(QColor(color))
        p.setFont(f)
        if center:
            p.drawText(QRect(x-150,y-24,300,36),Qt.AlignmentFlag.AlignCenter,s)
        else:
            p.drawText(x,y,s)
    def line(x,y,u,v,color,width=1,dash=False):
        p.setPen(QPen(QColor(color),width,Qt.PenStyle.DashLine if dash else Qt.PenStyle.SolidLine))
        p.drawLine(x,y,u,v)
    origin=events[0]['t']
    end=max(row[-1][0] for row in tracks.values())
    X=lambda t:84+round((t-origin)*1280/(end-origin))
    ymin=5*int(min(r[1] for rows in tracks.values() for r in rows)//5)
    ymax=5*(int(max(r[1] for rows in tracks.values() for r in rows)//5)+1)
    Y=lambda v:526-round(332*(v-ymin)/(ymax-ymin))
    label(50,58,'Tiny1-B   /   固定镜头切档后的温度变化',32,navy,True)
    label(50,99,'全画面温度中位数   ·   约每 0.5 秒采样   ·   没有新读数时留空',19)
    line(946,89,989,89,blue,4)
    label(1004,96,'高增益',19,navy)
    line(1110,89,1153,89,amber,4)
    label(1169,96,'低增益',19,navy)
    label(51,166,'°C',19,navy)
    for v in range(ymin,ymax+1,5):
        label(38,Y(v)+6,str(v))
        line(84,Y(v),1364,Y(v),'#dce5ef')
    for t in range(0,int(end-origin)+1,20):
        label(X(origin+t),562,str(t),center=True)
    label(1300,591,'时间 / 秒',16)
    for e in events:
        s={'manual_sent':'手动校正请求','high_sent':'切回高增益','low_sent':'切低增益'}.get(e['event'])
        if e.get('phase')=='restart_high' and e['event']=='begin':
            s='原档重开视频'
        if s:
            x=X(e['t'])
            line(x,175,x,526,'#8496aa',1,True)
            label(x,155,s,17,navy,True,True)
    for key,rows in tracks.items():
        col=amber if key.startswith('low') else blue
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(col))
        for i,(t,v,*_) in enumerate(rows):
            x,y=X(t),Y(v)
            if i and t-rows[i-1][0] < .85:
                line(X(rows[i-1][0]),Y(rows[i-1][1]),x,y,col,3)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(x-2,y-2,5,5)
    label(50,640,'曲线采用机芯输出的温度矩阵。固定视场便于比较档位变化，不能作为绝对温度标定。',18)
    p.end()
    if not out.save(str(path)):
        raise OSError(path)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log')
    parser.add_argument('png')
    args=parser.parse_args()
    events=read_log(args.log)
    tracks=analyze(events)
    for name,rows in tracks.items():
        print(name,len(rows),tail(rows),check_return(tracks['reference'],rows))
    render(events,tracks,args.png)
