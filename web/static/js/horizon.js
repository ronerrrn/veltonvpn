// VelTon — kinetic type and three closed ribbon surfaces.
(() => {
  const shot = document.querySelector('.horizon');
  const canvas = shot.querySelector('canvas');
  const wordmark = shot.querySelector('h1 img');
  const controls = shot.querySelector('.player');
  const playback = controls.querySelector('.playback');
  const menu = document.getElementById('navigation');
  function showName() {
    document.body.classList.add('type-error');
  }
  if (wordmark.complete && !wordmark.naturalWidth) showName();
  else wordmark.addEventListener('error', showName, {once: true});

  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  if (navigator.connection?.saveData ||
      navigator.deviceMemory <= 2 || navigator.hardwareConcurrency <= 2) return;

  // Twisted sweep around a closed path, with an elliptical cross section.
  const vertex = `#version 300 es
    precision highp float;
    uniform float columns;
    const float strips = 48.;
    uniform vec2 pointer;
    uniform bool plane, backdrop;
    uniform vec2 style;
    uniform float t, phase, aspect;
    out vec3 pos, normal, tangent;
    out vec2 uv;
    out float spread;
    out float edge;
    const float TAU = 6.28318530718;

    mat2 turn(float a) { return mat2(cos(a),sin(a),-sin(a),cos(a)); }

    vec3 path(float u) {
      vec3 arc = vec3(.537*sin(u) + .038*cos(3.*u+phase*.6),
                  .303*sin(2.*u+.45+.48*sin(phase)) + .134*sin(u) + .04*cos(3.*u+.2),
                  .36*cos(u) + .11*cos(2.*u+.7+phase*.35));
      if (style.x == 0. && style.y == 0.) return arc;
      vec3 loop = vec3(.64*sin(u), .31*sin(2.*u+phase*.35)-.168*sin(u), .33*cos(u));
      vec3 swirl = vec3(.444*sin(u)+.038*sin(2.*u),.337*cos(u)+.043*sin(3.*u-.34),.22*sin(2.*u+phase));
      return arc+(loop-arc)*style.x+(swirl-arc)*style.y;
    }
    vec3 wave(float u, float v) {
      float k = sin(u)*1.46;
      float waveY = .206*sin(3.21*k+6.6*t+phase*.26+.54*cos(v)) + .29*k;
      vec3 crest = vec3(k,waveY+.18*cos(v)+.12*sin(2.*k+v+t),cos(u)*.6+.24*sin(v+.37*k));
      crest.xy = turn(.53*sin(3.2*t))*crest.xy;
      return crest;
    }
    vec3 sweep(float u, float v, float split) {
      if (t >= .72) return wave(u,v);
      vec3 center = path(u);
      vec3 dir = normalize(path(u+.002)-path(u-.002)+vec3(.000001,0.,0.));
      vec3 side = normalize(cross(dir,vec3(0.,0.,1.)));
      vec3 up = cross(side,dir);
      float spin = u + sin(2.*u-.7+phase*.3)*.44 + .52*sin(phase*.85) + .54 + t*2.;
      float r = .255+.08*sin(u*3.+phase)+.022*sin(u*5.-phase*.5);
      r = mix(r,.18+.097*sin(u*2.+phase),style.y);
      float x = cos(v), y = sin(v);
      float crease = x*5.45+2.*sin(4.*u+.3*phase)+u*2.;
      float fold = .095*sin(crease) + .024*cos(crease*2.+u) + .015*sin(crease*1.5+u);
      vec2 section = vec2(x,y*.125+fold);
      section = mix(section,vec2(x,.46*y),style.x);
      section = mix(section,vec2(x,.83*y)*(.94+.072*cos(16.*v+u*3.)),style.y);
      vec2 p = turn(spin+style.x*(u+1.)+style.y*.88)*section;
      // The threads depart along separate trajectories on scroll.
      float billow = 1.+.21*sin(u*3.-v+t*6.);
      p += split*billow*vec2(cos(v+u+t*2.),sin(v+u+t*2.));
      vec3 q = center + (p.x*side+p.y*up)*r;
      q.xz = turn(pointer.x*.127 + t*1.23 + .13*sin(phase*.64)) * q.xz;
      q.yz = turn(pointer.y*.127 - t*.35) * q.yz;
      float roll = -.059 - .15*style.x + .39*style.y + t*.78 + .09*sin(phase*.5);
      q.xy = turn(roll+(.83+style.x*.88)*(1.-smoothstep(.51,1.08,aspect))) * q.xy;
      if (t <= .29) return q;
      return mix(q,wave(u,v),smoothstep(.29,.72,t));
    }
    void main() {
      if (plane || backdrop) {
        uv = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
        if (backdrop) {
          gl_Position = vec4(uv*2.-1.,.999,1.);
          return;
        }
        vec2 screen = (uv-.5)*vec2(1.,-.164*aspect)*(1.77-.22*smoothstep(.03,.41,t));
        // Keep the entire wordmark on the near plane through its scroll fade.
        gl_Position = vec4(screen,-1.,1.);
        return;
      }
      // One four-vertex cross section per column. All strips share the
      // index buffer and only differ by their position around the tube.
      float across = float(gl_VertexID % 4) / 3.;
      uv = vec2(float(gl_VertexID / 4)/columns, (float(gl_InstanceID)+across)/strips);
      edge = across-.5;
      spread = smoothstep(.075,.52,t);
      float opening = mix(style.x,1.,spread);
      float u = uv.x*TAU, v = (uv.y-.63/strips*edge*opening)*TAU;
      float split = spread*.54 + style.x*.19*(1.-spread);
      pos = sweep(u,v,split);
      // Reuse the centre point for both forward differences.
      vec3 a = sweep(u+.001,v,split)-pos;
      vec3 b = sweep(u,v+.001,split)-pos;
      tangent = normalize(a);
      normal = normalize(cross(b,a));
      float depth = 3.4-pos.z;
      float scale = (.682-.111*style.x-.066*style.y)*min(1.,.343+aspect*.66);
      scale *= 1.+.25*spread+1.29*smoothstep(.47,1.,t);
      float portrait = 1.-smoothstep(.48,.95,aspect);
      vec2 offset = vec2(.016-.072*portrait*(1.-style.x-style.y),.09-.134*style.x-.07*style.y);
      gl_Position = vec4(pos.xy*vec2(1./aspect,1.)*6.8*scale+offset*depth, depth-1.6, depth);
    }`;
  const fragment = `#version 300 es
    precision highp float;
    in vec3 pos, normal, tangent;
    in vec2 uv;
    in float spread;
    in float edge;
    uniform float t, aspect;
    out vec4 color;
    uniform bool plane, backdrop;
    uniform vec2 style;
    uniform sampler2D title;
    uniform vec2 pixel;
    // A soft wave of light follows the last strands into the paper section.
    float paper(vec2 p) {
      float edge = .48*(p.x-.5)+.12*sin(5.*p.x+2.);
      return smoothstep(-.26,.26,(t-.77)*7.+.5-p.y+edge);
    }
    float grain(vec2 pixel) {
      return fract(52.982 * fract(dot(pixel,vec2(.06711056,.00583715))))-.5;
    }
    float panel(float x,float edge) {
      return 1.-smoothstep(1.-edge,1.,abs(x));
    }
    // Reflected strips of light in the virtual studio.
    float studio(vec3 r) {
      float k = r.y+.25*r.x+.1*r.z;
      float s = .004 + .035*max(r.y+.35,0.);
      s += 1.46*panel((k-.76)/.24,.99)*smoothstep(-.33,.15,-r.z);
      s += .36*panel((k-.44)/.024,.95)*smoothstep(-.5,.4,-r.z);
      s += .62*panel((r.x-.91)/.18,.92)*smoothstep(-.7,.1,r.y);
      s += .76*panel((r.x+.87)/.147,.97)*smoothstep(-.9,.05,-r.y);
      s += .67*panel((r.x+.69)/.075,.94)*smoothstep(-.3,.5,r.z);
      s += 1.1*panel((r.y+.77)/.22,.96)*smoothstep(-.8,.4,r.x);
      s += .21*panel((r.z-.65)/.055,.99)*smoothstep(-.4,.15,r.y);
      s += .4*pow(max(0.,dot(r,vec3(.22,.6,.769))),10.);
      return s;
    }
    void main(){
      vec2 screen = gl_FragCoord.xy*pixel;
      float exposure = t > .6 ? paper(screen) : 0.;
      if (backdrop) {
        color = vec4(vec3(mix(.027,1.,exposure)),1.);
        return;
      }
      float titleOpacity = 1.-smoothstep(.11,.35,t);
      if (plane) {
        if (uv.x>1. || uv.y>1.) discard;
        color = vec4(vec3(.977),texture(title,uv).a*titleOpacity);
        return;
      }
      vec3 eye = normalize(vec3(0.,0.,3.4)-pos);
      vec3 n = normalize(normal);
      float facing = dot(n,eye);
      if (facing < 0.) n = -n;

      float x = uv.y*6.2831853;
      float h = x*266.;
      float line = cos(h)*clamp(1.-fwidth(h)/5.,0.,1.);
      n=normalize(n+cross(n,tangent)*(line*.003));
      // Pleated highlights on the third cast.
      if (style.y > 0.) {
        float rib = 16.*x+uv.x*18.849556;
        float ridge = sin(rib)*clamp(1.-fwidth(rib)/4.,0.,1.);
        n = normalize(n+.016*style.y*ridge*cross(n,tangent));
      }
      float rim = max(0.,1.-dot(n,eye));
      float fresnel = rim*rim*rim*rim;
      vec3 r = reflect(-eye,n);
      float light = studio(r);
      float ao = smoothstep(-.5,.38,pos.z)*.83+.17;
      float c = (light+.18*fresnel+.064*max(n.y,0.))*ao;
      c=pow(max(c,0.),.825)*(1.+line*.25)+line*.062;
      c *= .4+.6*smoothstep(-.55,.14,pos.z);
      // Soften bright reflections behind the letters, even on the nearest folds.
      float shadow = 1.-smoothstep(.07,.21,abs(screen.y-.5)/aspect);
      c = mix(c, c/(1.+c), shadow*titleOpacity);
      c = mix(c, (.085+c)*.94,style.x);
      c=mix(c,(.112+c*1.35+.48*max(n.y,0.))*smoothstep(-.32,.68,pos.z),spread);
      c += .088*grain(gl_FragCoord.xy);
      c *= smoothstep(0., min(.15, .017+fwidth(facing)*.64), abs(facing));
      float fade = 1.-smoothstep(.61,.915,t-.315*screen.y);
      // Fade the last pixel of a separated strip instead of multisampling
      // the entire framebuffer, including the empty parts of the scene.
      float gap = mix(style.x,1.,spread);
      float coverage = smoothstep(0., clamp(fwidth(edge)*.8,.0001,.44), .5-abs(edge));
      c *= mix(1.,coverage,.85*smoothstep(.04,.31,gap));
      color = vec4(vec3(mix(c,1.-c*.76*fade,exposure)),1.);
    }`;

  async function createRenderer(gl) {
    const parallel = gl.getExtension('KHR_parallel_shader_compile');
    const program = gl.createProgram();
    function attach(type, code) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, code);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    attach(gl.VERTEX_SHADER, vertex);
    attach(gl.FRAGMENT_SHADER, fragment);
    gl.linkProgram(program);
    // Keep the poster interactive while the driver compiles both shaders.
    while (parallel && !gl.isContextLost() &&
           !gl.getProgramParameter(program, parallel.COMPLETION_STATUS_KHR)) {
      await new Promise(resolve => setTimeout(resolve, 16));
    }
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    const uniform = key => gl.getUniformLocation(program, key);
    const phase = uniform('phase'), time = uniform('t'), aspect = uniform('aspect'), pointer = uniform('pointer');

    const style = uniform('style'), plane = uniform('plane');
    const backdrop = uniform('backdrop'), pixel = uniform('pixel');
    // Draw the same strip 48 times. Reducing the number of columns only
    // shortens the draw call, without rebuilding or uploading a new mesh.
    const columns = uniform('columns');
    const maxCols = 160;
    const indices = new Uint16Array(maxCols*18);
    for (let col = 0; col < maxCols; col++) {
      for (let row = 0; row < 3; row++) {
        const i = col*4+row;
        indices.set([i,i+4,i+5, i+5,i+1,i], col*18+row*6);
      }
    }
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW);
    // Rasterise the same local SVG used for the still.
    const logo = document.createElement('canvas');
    logo.width = 2000;
    logo.height = 328;
    logo.getContext('2d').drawImage(wordmark, 0, 0, logo.width, logo.height);
    gl.bindTexture(gl.TEXTURE_2D,gl.createTexture());
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,logo);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
    gl.enable(gl.DEPTH_TEST);
    gl.clearColor(.027, .027, .027, 1);
    let bufferWidth = 0, bufferHeight = 0, reduced;
    return (t, width, height, compact) => {
      // The mobile address bar changes the CSS height on each scroll tick.
      // Keep the projection current without reallocating for each pixel.
      if (compact !== reduced || width !== bufferWidth || Math.abs(height-bufferHeight) > 0.16*bufferHeight) {
        bufferWidth = width;
        bufferHeight = height;
        reduced = compact;
        const budget = width < 800 ? 840000 : 1800000;
        const limit = compact ? budget * .52 : budget;
        const ratio = Math.min(2, Math.max(1.2, devicePixelRatio), Math.sqrt(limit/(width*height)));
        const w = Math.round(width*ratio), h = Math.round(height*ratio);
        if (canvas.width !== w) canvas.width = w;
        if (canvas.height !== h) canvas.height = h;
        gl.viewport(0, 0, w, h);
        gl.uniform2f(pixel, 1/w, 1/h);
      }
      gl.uniform1f(aspect, width/height);
      gl.uniform1f(time, t);
      gl.uniform2f(style, weave, alloy);
      gl.uniform1f(phase, .67*Math.sin(angle)+.23*Math.sin(angle*1.72));
      gl.uniform2f(pointer, x, y);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.uniform1i(plane, 0);
      if (t > .6) {
        gl.uniform1i(backdrop, 1);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        gl.uniform1i(backdrop, 0);
      }
      const count = compact ? 112 : maxCols;
      gl.uniform1f(columns, count);
      gl.drawElementsInstanced(gl.TRIANGLES, count*18, gl.UNSIGNED_SHORT, 0, 48);
      if (t >= .35) return;
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
      gl.uniform1i(plane, 1);
      gl.drawArrays(gl.TRIANGLES,0,3);
      gl.disable(gl.BLEND);
    };
  }

  let render;
  let started = false, paused = false;
  let frame = 0, last = 0, next = 0;
  let angle = 0, x = 0, y = 0, aimX = 0, aimY = 0;
  let form = 0, weave = 0, alloy = 0;
  let fromWeave = 0, fromAlloy = 0, morph = 1;
  let width = 0, height = 0, progress = 0, visible = false;
  let sceneEnd = Infinity;
  let dirty = true, compact = false, slowFrames = 0, fastFrames = 0;

  async function load() {
    started = true;
    await wordmark.decode();
    const gl = canvas.getContext('webgl2', {
      alpha: false, antialias: false, failIfMajorPerformanceCaveat: true
    });
    if (!gl) return;
    render = await createRenderer(gl);
    if (gl.isContextLost() || gl.getError() !== gl.NO_ERROR) throw Error('Scene unavailable');
    schedule();
  }

  function schedule() {
    if (!frame) frame = requestAnimationFrame(draw);
  }

  function measure() {
    dirty = true;
    schedule();
  }

  function onScroll() {
    // Once the hero is offscreen, leave the frame queue empty until we return.
    if (!visible && scrollY >= sceneEnd) return;
    measure();
  }

  // Ignore pauses and isolated long frames. Recover only after sustained
  // headroom so that a device on the threshold doesn't resize continuously.
  function adapt(elapsed) {
    if (elapsed > 250) {
      fastFrames = 0;
      return;
    }
    if (compact) {
      fastFrames = elapsed < 19 ? fastFrames + 1 : 0;
      if (fastFrames >= 180) {
        compact = false;
        slowFrames = 0;
      }
    } else {
      slowFrames = elapsed > 25 ? slowFrames + 1 : Math.max(0, slowFrames - 1);
      if (slowFrames >= 12) {
        compact = true;
        fastFrames = 0;
      }
    }
  }

  function draw(now) {
    frame = 0;
    if (document.hidden || motion.matches || menu.open) {
      last = 0;
      return;
    }
    // Don't displace the content if the user has followed a link or
    // started reading before the scene is ready.
    if (!shot.classList.contains('rolling')) {
      if (scrollY > 0) return;
      if (!started) load().catch(fallback);
      if (!render) return;
      shot.classList.add('rolling');
      controls.hidden = false;
      dirty = true;
    }
    const moved = dirty;
    if (dirty) {
      dirty = false;
      const rect = shot.getBoundingClientRect();
      width = rect.width;
      height = canvas.clientHeight;
      sceneEnd = shot.nextElementSibling.getBoundingClientRect().top + scrollY;
      visible = width > 0 && height > 0 && scrollY < sceneEnd;
      progress = Math.min(1, Math.max(0, -rect.top / Math.max(1, rect.height-height)));
    }
    if (!visible) {
      last = 0;
      return;
    }

    // Follow 60 Hz displays without dropping every second frame. Scroll,
    // resizes and controls should never have to wait for the next idle tick.
    if (!paused && !moved && now < next-1) {
      schedule();
      return;
    }
    const interval = 1000/60;
    next = (moved || Math.abs(now-next) >= interval ? now : next) + interval;
    const dt = last ? Math.min(80, now-last) : interval;
    if (!paused) {
      if (last) adapt(now-last);
      angle += dt*.00024;
      x += (aimX-x)*(1-Math.exp(-dt/155));
      y += (aimY-y)*(1-Math.exp(-dt/155));
    }
    last = paused || progress === 1 ? 0 : now;
    // Ease both ends, including quick changes midway through a transition.
    if (morph < 1) {
      morph = paused ? 1 : Math.min(1, morph + dt / 900);
      const blend = morph * morph * (3 - 2 * morph);
      weave = fromWeave * (1 - blend) + Number(form === 1) * blend;
      alloy = fromAlloy * (1 - blend) + Number(form === 2) * blend;
    }
    render(progress, width, height, compact && !paused);
    if (!paused && progress < 1) schedule();
  }

  function collapse() {
    last = 0;
    if (!shot.classList.contains('rolling')) return;
    const section = shot.nextElementSibling;
    const before = section.getBoundingClientRect().top;
    shot.classList.remove('rolling');
    controls.hidden = true;
    if (before < innerHeight) {
      scrollBy({top:section.getBoundingClientRect().top - before, behavior:'instant'});
    } else {
      scrollTo({top:0, behavior:'instant'});
    }
  }

  function fallback() {
    render = null;
    collapse();
  }

  playback.addEventListener('click', () => {
    paused = !paused;
    next = 0;
    playback.classList.toggle('paused', paused);
    playback.title = paused ? 'Продолжить анимацию' : 'Приостановить анимацию';
    playback.setAttribute('aria-label', playback.title);
    schedule();
  });
  for (const button of controls.querySelectorAll('[data-shift]')) {
    button.addEventListener('click', () => {
      fromWeave = weave;
      fromAlloy = alloy;
      morph = 0;
      form = (form+Number(button.dataset.shift)+3)%3;
      next = 0;
      controls.querySelector('.edition b').textContent = '0'+(form+1);
      schedule();
    });
  }
  shot.addEventListener('pointermove', event => {
    aimX = event.clientX/innerWidth*2-1;
    aimY = event.clientY/innerHeight*2-1;
  });
  shot.addEventListener('pointerleave', () => { aimX = aimY = 0; });
  canvas.addEventListener('webglcontextlost', fallback);
  motion.addEventListener('change', () => {
    if (motion.matches) collapse();
    else schedule();
  });
  menu.addEventListener('close', schedule);
  addEventListener('scroll', onScroll, {passive:true});
  addEventListener('resize', measure);
  document.addEventListener('visibilitychange', measure);
  schedule();
})();
