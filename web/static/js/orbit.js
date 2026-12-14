'use strict';

// Orthographic camera. The CPU projects the route geometry with the same
// longitude, latitude, and radius used for the inverse map in the shader.
const surfaceShader = `#version 300 es
precision highp float;
uniform sampler2D night;
uniform vec2 size, center, angle;
uniform float radius, clock, flight, dive, portrait;
out vec4 colour;

float hash(vec2 p) {
  vec3 r = fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));
  r += dot(r,r.yzx+33.33);
  return fract((r.x+r.y)*r.z);
}
vec4 globe(vec2 pos) {
  vec2 p = (pos-center)/radius;
  float d = length(p);
  float side = max(0.,d-1.);
  float sunrise = exp(-abs(p.x-.095)*7.)*(1.-flight);
  float glare = (.45+.65*sunrise);
  vec3 blue = vec3(.07,.37,1.);
  vec3 ice = vec3(.43,.94,1.);
  if (d>=1.) {
    float a = exp(-side*24.) + .3*exp(-side*6.);
    vec3 glow = (blue * (1.3*exp(-side*67.)+.36*a)
                + ice*(1.22*exp(-side*290.)+sunrise*exp(-side*36.)))*glare;
    return vec4(glow, min(a*.6,.86));
  }
  float z = sqrt(max(0.,1.-d*d));
  float lat = asin(clamp(p.y*cos(angle.y)+z*sin(angle.y),-1.,1.));
  float lon = atan(p.x,z*cos(angle.y)-p.y*sin(angle.y))+angle.x;
  vec2 uv = vec2(.5+lon/6.2831853,.5-lat/3.14159265);
  vec3 tex = texture(night,uv).rgb;
  float land = max(tex.b-.048,0.);
  float city = max(tex.r-.062,0.);
  float detail = hash(floor(uv*vec2(33000.,16500.)));
  vec3 lights = mix(vec3(.24,.63,1.52),vec3(.92,.99,1.),smoothstep(.17,.8,city));
  vec3 ground = vec3(.002,.011,.036) + vec3(.026,.29,.88)*land;
  ground += lights * pow(city,.80) * (1.03+detail*1.1);
  ground += vec3(.014,.028,.075)*detail*min(1.,land*16.);
  float rim = pow(1.-z,3.);
  vec3 sky = blue*(rim*1.35+.21*pow(1.-z,1.2)) + ice*(pow(rim,4.)+sunrise*rim*.78);
  vec3 c = ground*(1.-.6*rim) + sky*(glare+.34);
  c += vec3(.13,.31,.52)*sunrise*pow(1.-z,1.6);
  return vec4(c,1.);
}

// Along the cylindrical wall, each filament gets an independent phase,
// velocity, thickness and colour. Inverse depth keeps the centre distant.
vec3 tunnel(vec2 pos) {
  vec2 offset = mix(vec2(.69,.52),vec2(.5,.67),portrait);
  vec2 p = (pos-size*offset)/min(size.x,size.y);
  float r = length(p);
  float depth = .24/max(.015,r);
  float turn = atan(p.y,p.x)/6.2831853 + .5;
  float t = clock*.14+dive*5.;
  float twist = .053*sin(depth+clock*.12) + .08*r + dive*.17;
  float stripe = (turn+twist)*256.;
  float id = floor(stripe);
  float seed = hash(vec2(id,3.));
  float dist = abs(fract(stripe)-.5);
  float dash = fract(depth*.33 - t*(.44+seed*.3)+seed*4.);
  vec3 tint = mix(vec3(.09,.27,1.),vec3(.08,.99,1.),seed*seed);
  vec3 rays = tint * (exp(-dist*16.)+.13) * pow(dash,5.) * (1.7*seed+.15);
  float edge = abs(fract(depth*1.65-t)-.5);
  float rings = exp(-edge*66.)+.14*exp(-edge*11.);
  vec3 colour = rays + vec3(.08,.36,1.)*rings*(.22+.35*sin(turn*18.+t));
  colour += vec3(.035,.18,.52)*exp(-r*4.);
  colour *= smoothstep(.015,.16,r);
  colour += vec3(.24,.75,1.)*exp(-r*24.)*2.;
  float shade = mix(smoothstep(.03,.54,pos.x/size.x),smoothstep(.28,.65,pos.y/size.y),portrait);
  return colour*(.09+.91*shade)+vec3(.005,.017,.05);
}
void main() {
  vec2 pos = gl_FragCoord.xy;
  vec4 pixel = dive < .999 ? globe(pos) : vec4(0.);
  if(dive>0.) pixel = mix(pixel, vec4(tunnel(pos),1.),dive);
  colour = pixel;
}`;

function makeGlobe(canvas, gl, image) {
  const program = gl.createProgram();
  function attach(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
    gl.deleteShader(shader);
  }
  attach(gl.VERTEX_SHADER, `#version 300 es
    void main() {
      vec2 vertex = vec2((gl_VertexID<<1)&2,gl_VertexID&2);
      gl_Position=vec4(vertex*2.-1.,0.,1.);
    }`);
  attach(gl.FRAGMENT_SHADER, surfaceShader);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  const fields = {};
  for (const key of ['size','center','angle','radius','clock','flight','dive','portrait']) {
    fields[key] = gl.getUniformLocation(program, key);
  }
  return camera => {
    const {width, height} = canvas;
    const k = width / camera.w;
    gl.viewport(0,0,width,height);
    gl.uniform2f(fields.size, width,height);
    gl.uniform2f(fields.center, camera.x*k, height-camera.y*k);
    gl.uniform2f(fields.angle, camera.lon,camera.lat);
    gl.uniform1f(fields.radius, camera.r*k);
    for (const key of ['clock','flight','dive','portrait']) gl.uniform1f(fields[key],camera[key]);
    gl.drawArrays(gl.TRIANGLES,0,3);
  };
}

const rad = Math.PI / 180;
const mix = (a,b,t) => a+(b-a)*t;
function smooth(a,b,v) {
  const t = Math.min(1,Math.max(0,(v-a)/(b-a)));
  return t*t*(3-2*t);
}

// City anchors are geographic references for the illustration, not server inventory.
const cities = [
  [-74,41],[-0.12,51.5],[13.4,52.5],[24.9,60.2],[37.6,55.8],[29,41],
  [2.4,48.9],[-3.7,40.4],[55.2,25.2],[77,28.6],[116,40],[139,36],
  [-122,38],[-46,-23],[151,-34],[-21.9,64.1],[12.5,41.9],[69,41],
  [60,57],[30,60],[-87,42],[104,1],[18,-34],[-9.1,38.7]
];
const links = [
  [0,1],[1,3],[2,4],[3,18],[4,8],[6,2],[6,5],[2,5],[5,18],[4,10],
  [7,1],[5,9],[7,13],[9,11],[10,14],[12,11],[1,15],[15,0],[4,17],
  [8,16],[0,20],[8,21],[14,21],[9,22],[22,23],[16,23],[16,2],[3,19],[15,3]
];

function vector(lon,lat) {
  return [Math.sin(lon*rad)*Math.cos(lat*rad),Math.sin(lat*rad),Math.cos(lon*rad)*Math.cos(lat*rad)];
}

const nodes = cities.map(point => vector(...point));
const routes = links.map(([a,b]) => {
  const start = nodes[a], end = nodes[b];
  const distance = Math.hypot(...start.map((v,i)=>v-end[i]));
  return Array.from({length: 57}, (_,i) => {
    const t = i/56;
    const xyz = start.map((v,j)=>mix(v,end[j],t));
    const height = 1 + .21*Math.min(.92,distance)*Math.sin(t*Math.PI);
    return xyz.map(v=>v*height/Math.hypot(...xyz));
  });
});

function projection({x,y,r,lon,lat}) {
  const c = Math.cos(lon), s = Math.sin(lon);
  const cos = Math.cos(lat), sin = Math.sin(lat);
  return ([a,b,d]) => {
    const z = a*s+d*c;
    const u = a*c-d*s;
    const v = b*cos-z*sin;
    return {x:x+u*r, y:y-v*r, visible:b*sin+z*cos>0 || u*u+v*v>1};
  };
}

function luminousPoint() {
  const tile = document.createElement('canvas');
  tile.width = tile.height = 96;
  const ctx = tile.getContext('2d');
  const g = ctx.createRadialGradient(48,48,0,48,48,48);
  for(const [at,color] of [[0,'#fff'],[.075,'#fff'],[.115,'#bfffff'],[.23,'#36e9ffad'],[.45,'#2ba5ff55'],[1,'#0060ff00']]) g.addColorStop(at,color);
  ctx.fillStyle = g;
  ctx.fillRect(0,0,96,96);
  return tile;
}

const spark = luminousPoint();
const pinLabels = [document.querySelector('#speed-tag'),document.querySelector('#privacy-tag')];

function drawRoutes(ctx, camera) {
  const {w,h,clock,flight,dive,portrait} = camera;
  const project = projection(camera);
  const scale = Math.min(1.35,Math.max(.7,w/1440));
  const size = scale*(1.-flight*.38);
  ctx.globalCompositeOperation = 'lighter';
  ctx.globalAlpha = 1-dive;
  for (const [i,route] of routes.entries()) {
    const trail = route.map(project);
    if (!trail.some(p=>p.visible && p.x>=0 && p.x<w && p.y>=0 && p.y<h)) continue;
    const pulse = ((clock*(.12+(i%6)*.014)+i*.618)%1)*1.32-.12;
    let last = false;
    ctx.beginPath();
    for(const p of trail) {
      if(p.visible) {
        if(last) ctx.lineTo(p.x,p.y);
        else ctx.moveTo(p.x,p.y);
      }
      last=p.visible;
    }
    ctx.lineWidth = size*4;
    ctx.strokeStyle = '#1587ff24';
    ctx.stroke();
    ctx.lineWidth = size;
    ctx.strokeStyle = i%3 === 0 ? '#bdeeff94' : '#52cdffba';
    ctx.stroke();
    if (pulse<0 || pulse>1) continue;
    const part = pulse*(trail.length-1);
    const idx = Math.floor(part);
    const p = trail[idx], q = trail[idx+1] || p;
    if (!p.visible) continue;
    const x = mix(p.x,q.x,part-idx), y = mix(p.y,q.y,part-idx);
    const tail = Math.max(0,idx-8);
    const gradient = ctx.createLinearGradient(trail[tail].x,trail[tail].y,x,y);
    gradient.addColorStop(0,'#57dfff00');
    gradient.addColorStop(1,'#e3ffff');
    ctx.strokeStyle = gradient;
    ctx.beginPath();
    for (let j=tail;j<=idx;j++) {
      if(trail[j].visible) ctx.lineTo(trail[j].x,trail[j].y);
    }
    ctx.lineTo(x,y);
    ctx.lineWidth = size*1.85;
    ctx.stroke();
    ctx.drawImage(spark,x-17*size,y-17*size,34*size,34*size);
  }
  const points = nodes.map(project);
  for(const [i,p] of points.entries()) {
    if(!p.visible) continue;
    const radius = (36+5*Math.sin(i+clock*2))*size;
    ctx.drawImage(spark,p.x-radius,p.y-radius,radius*2,radius*2);
    ctx.beginPath();
    ctx.ellipse(p.x,p.y,radius*.36,radius*.2,0,0,2*Math.PI);
    ctx.strokeStyle = '#b4f8ff99';
    ctx.lineWidth = 1;
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = 'source-over';
  const pins = portrait ? [6,17] : [1,18];
  for (const [i,tag] of pinLabels.entries()) {
    const p = points[pins[i]];
    const x = Math.min(w-tag.offsetWidth-12,Math.max(12,p.x+(i ? 20 : -tag.offsetWidth-20)));
    const y = Math.max(h*.465,p.y-tag.offsetHeight-9);
    tag.style.transform = 'translate3d('+x+'px,'+y+'px,0)';
    tag.style.opacity = p.visible ? 1-smooth(0,.1,flight) : 0;
  }
}
function starField() {
  const tile = document.createElement('canvas');
  tile.width = tile.height = 1200;
  const ctx = tile.getContext('2d');
  for (let i=0;i<2000;i++) {
    const x=Math.random()*1200, y=Math.random()*1200;
    ctx.fillStyle = 'rgba(194,226,255,'+Math.random()*.75+')';
    const r = Math.pow(Math.random(),4)*1.6+.5;
    ctx.fillRect(x,y,r,r);
    if(i%65===0) ctx.drawImage(spark,x-6,y-6,12,12);
  }
  const layer = document.createElement('div');
  layer.style.cssText = 'position:absolute;inset:-4%;background:url('+tile.toDataURL()+') repeat center/900px;opacity:.76';
  $('.cosmos').after(layer);
  return layer;
}

async function startOrbit() {
  const section = $('.journey'), view = $('.viewport');
  const canvas = $('#earth'), routesLayer = $('#paths');
  const ctx = routesLayer.getContext('2d');
  const gl = canvas.getContext('webgl2', {alpha:true, depth:false, antialias:false, powerPreference:'low-power'});
  if (!gl) return;
  section.classList.add('loading');
  const img = new Image();
  img.src = '/static/peak/' + (innerWidth<=760 || gl.getParameter(gl.MAX_TEXTURE_SIZE)<8192 ? 'night-small' : 'night')+'.webp';
  await img.decode();
  const render = makeGlobe(canvas, gl, img);
  const stars = starField();
  const title = $('.wordmark'), foot = $('.hero-foot');
  const chapters = [$('.privacy'),$('.speed')];
  const meter = $('.flight-progress');
  let w,h,ratio,horizon,portrait,scroll=0,goal=0,clock=0,last=0;
  const started = performance.now();
  let mouseX=0,mouseY=0,dx=0,dy=0,frame,visible=true;
  const schedule = () => {
    if(!frame && visible && !document.hidden) frame=requestAnimationFrame(draw);
  };
  const measure = () => {
    const rect = section.getBoundingClientRect();
    goal = motion.matches ? Math.max(0,Math.min(1,-rect.top/Math.max(1,rect.height-h))) : 0;
    schedule();
  };
  const resize = () => {
    w = view.clientWidth;
    h = view.clientHeight;
    ratio = Math.min(1.7,devicePixelRatio,Math.sqrt(2950000/(w*h)));
    for (const layer of [canvas,routesLayer]) {
      layer.width = Math.round(w*ratio);
      layer.height = Math.round(h*ratio);
    }
    ctx.setTransform(ratio,0,0,ratio,0,0);
    horizon = parseFloat(getComputedStyle(view).getPropertyValue('--horizon'))/100;
    portrait = Number(w<=h);
    measure();
    scroll=goal;
  };
  function draw(now) {
    frame=0;
    const dt = Math.min((now-last)/1000,.065);
    last = now;
    if(motion.matches) clock+=dt;
    const follow = 1-Math.exp(-dt*16);
    scroll=mix(scroll,goal,follow);
    dx=mix(dx,mouseX,follow*.56);
    dy=mix(dy,mouseY,follow*.56);
    const flight = smooth(.015,.42,scroll);
    const zoom = smooth(.5,.8,scroll);
    const dive = smooth(.625,.789,scroll);
    const intro = motion.matches ? 1-smooth(0,1150,now-started) : 0;
    const r0 = portrait ? Math.max(w*.83,h*.61) : w*.83;
    const r1 = portrait ? Math.min(w*.41,h*.245) : Math.min(w*.261,h*.407);
    const camera = {
      w,h,clock,flight,dive,portrait,
      r: mix(r0,r1,flight) * (1+zoom*4.3),
      x: w*mix(.5,portrait ? .5 : .704,flight),
      y: mix(h*(horizon+intro*.085)+r0,h*(portrait ? .316 : .5),flight),
      lon: (13+Math.sin(clock*.086)*6+dx*4+flight*55+scroll*33+zoom*37)*rad,
      lat: (-11+dy*3+flight*39+zoom*13)*rad
    };
    render(camera);
    ctx.clearRect(0,0,w,h);
    if(dive<1) drawRoutes(ctx,camera);

    const exit=smooth(0,.205,scroll);
    stars.style.transform='translate3d('+dx*10+'px,'+dy*10+'px,0)';
    stars.style.opacity=.8*(1-dive);
    view.style.setProperty('--sky',1-flight*.7);
    view.style.setProperty('--foot',1-exit);
    view.style.setProperty('--exit',exit*60+'px');
    title.style.transform='translate3d('+dx*7+'px,'+(dy*5+exit*h*.25)+'px,0) scale('+(1+exit*.12)+')';
    title.style.opacity=1-exit;
    foot.inert=exit>.9;
    const opacity = [smooth(.24,.375,scroll)*(1-smooth(.53,.652,scroll)), smooth(.7,.82,scroll)];
    chapters.forEach((chapter,i) => {
      chapter.style.opacity=opacity[i];
      chapter.style.transform='translateY(calc(-50% + '+(1-opacity[i])*46+'px))';
    });
    meter.style.opacity=flight;
    meter.firstElementChild.style.transform='scaleX('+scroll+')';
    if(motion.matches) schedule();
  }

  section.classList.replace('loading','live');
  new ResizeObserver(resize).observe(view);
  resize();
  new IntersectionObserver(([entry])=>{
    visible=entry.isIntersecting;
    if(visible) measure();
  }).observe(section);
  addEventListener('pointermove', e=>{
    if(e.pointerType!=='mouse' || !motion.matches) return;
    mouseX=e.clientX/w-.5;
    mouseY=e.clientY/h-.5;
  },{passive:true});
  addEventListener('scroll',measure,{passive:true});
  motion.addEventListener('change',resize);
  document.addEventListener('visibilitychange',schedule);
  canvas.addEventListener('webglcontextlost', () => {
    visible=false;
    cancelAnimationFrame(frame);
    section.classList.remove('live');
  });
}

startOrbit().catch(() => $('.journey').classList.remove('live','loading'));
for (const card of $$('.plan')) {
  card.addEventListener('pointermove', e => {
    if(!motion.matches) return;
    const bounds = card.getBoundingClientRect();
    card.style.setProperty('--x', e.clientX-bounds.left+'px');
    card.style.setProperty('--y', e.clientY-bounds.top+'px');
  });
}
const showroom = $('.showroom');
function showDevice(platform) {
  showroom.dataset.platform = platform;
  showroom.classList.toggle('desktop', ['Windows','macOS'].includes(platform));
  setDeviceCaption(platform);
}
function setDeviceCaption(platform) {
  const caption = showroom.querySelector('.display span');
  caption.textContent = platform;
  if (motion.matches) caption.animate([{opacity:0},{opacity:1}], {duration:500});
}
for(const button of $$('#connect [data-os]')) {
  button.addEventListener('click',()=>showDevice(button.dataset.os));
  if(button.getAttribute('aria-pressed') === 'true') showDevice(button.dataset.os);
}
if(motion.matches && !location.hash) {
  const shutters=document.createElement('div');
  shutters.className='shutters';
  shutters.setAttribute('aria-hidden','true');
  for(let i=0;i<10;i++) {
    const strip=document.createElement('i');
    strip.style.animationDelay=(i*.022)+'s';
    shutters.append(strip);
  }
  $('.viewport').append(shutters);
  shutters.lastElementChild.addEventListener('animationend',()=>shutters.remove(),{once:true});
}
