// The camera looks along +Z. One shared cross-section joins the salt cap,
// fractured cliff and underside. The plain continues beneath the fold.
(() => {
  const shot = document.querySelector('.horizon');
  const canvas = shot.querySelector('canvas');
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  if (navigator.connection?.saveData ||
      navigator.deviceMemory <= 2 || navigator.hardwareConcurrency <= 2) return;

  const vertex = `#version 300 es
    precision highp float;
    layout(location = 0) in vec2 grid;
    uniform sampler2D relief;
    uniform int part;
    uniform float t, aspect, portrait;
    uniform vec3 eye;
    out vec3 world;
    out vec2 uv;
    out float depth;

    float rock(vec2 p, float mip) {
      return textureLod(relief, p, mip).r - 0.5;
    }

    void main() {
      float slope = mix(0.52, 0.68, portrait);
      float pan = .062 - (.24 + portrait*.09) * smoothstep(.055,.41,t) + (.17 + portrait*.09) * smoothstep(.49,.85,t);
      uv = grid;
      if (part == 0) {
        uv = vec2((grid.x - 0.5) * aspect, grid.y - 0.5 - pan*0.5);
        gl_Position = vec4(grid*2.0-1.0, 1., 1.);
        return;
      }

      if (part == 1) {
        // Concentrate vertices near the lens, in the foreground.
        float z = 0.15 + 145. * grid.y * grid.y * grid.y;
        vec2 p = vec2(eye.x + (grid.x*2.-1.)*(z*slope*aspect+1.), eye.z + z);
        float h = rock(p/15.,1.)*.095 + rock(p/3.,2.)*.022;
        world = vec3(p.x,h,p.y);
        uv = p;
      } else if (part <= 4) {
        float x = (grid.x - .5) * 100.;
        float along = part == 3 ? 0. : grid.y;
        float layer = part == 3 ? grid.y : (part == 2 ? 1. : 0.);
        float z = 26. + along*37. + 2.4*sin(x*.13+along*4.) + .085*x;
        float crack = rock(vec2(x/24.,along*.8),1.);
        z += 3.1*crack + .7*rock(vec2(x/6.,along*2.),1.);
        vec2 p = vec2(x,z);
        float rough = rock(p/28.,1.);
        float detail = rock(p/5.,1.);
        float ridge = sin(along*3.14159);
        // Uplift starts at the back left. As the wave reaches the lip it
        // exposes a fault, then the roof clears the path of the camera.
        float delay = .07*sin(.095*x) - .17*along;
        float lift = smoothstep(.12+delay,.57+delay,t)*smoothstep(0.,.09,t);
        float axis = -13.+16.*smoothstep(.16,.55,t)+3.*sin(along*5.);
        float span = mix(32.,18.,smoothstep(.25,.68,t)) + 6.*ridge;
        float d = (x-axis)/span;
        float arc = 1.-d*d;
        float height = (15.8 - 3.8*along + ridge*4.)*arc + 3.1*rough + detail*.56;
        float thickness = 6.6 + 1.6*ridge + 2.8*crack;
        float y = -.12 + lift*height - (1.-layer)*thickness;
        float rockFace = rock(vec2(x/10.,layer*.18),.8);
        if (part == 3 && layer > 0. && layer < 1.) {
          z += (rockFace*1.2 + .12*sin(47.*layer))*sin(3.14159*layer);
        }
        world = vec3(x,y,z);
        uv = part == 3 ? vec2(x*.070,layer) : p;
      } else {
        // Two visible faces of a freestanding basalt slab.
        vec2 corner = part == 5 ? mix(vec2(-.33,20.),vec2(.21,19.84),grid.x)
                               : mix(vec2(.21,19.84),vec2(.36,20.35),grid.x);
        world = vec3(corner.x, grid.y*2.18-.04, corner.y);
      }

      vec3 p = world-eye;
      depth = p.z;
      gl_Position = vec4(p.x/(aspect*slope),p.y/slope+pan*p.z,p.z*.999-.16,p.z);
    }`;

  const fragment = `#version 300 es
    precision highp int;
    precision highp float;
    uniform int part;
    uniform float t;
    uniform sampler2D salt, shale, relief;
    in vec3 world;
    in vec2 uv;
    in float depth;
    out vec4 color;

    float grain(vec2 pixel) {
      return fract(52.982 * fract(dot(pixel,vec2(.06711056,.00583715))))-.5;
    }
    float noise(vec2 p) { return texture(relief,p).r-.5; }

    float sky(float light) {
      float h = max(0.,uv.y);
      float haze = exp(-h*14.) * (.35 + .70*exp(-abs(uv.x+.31)*2.4));
      float mountains = .005 + .047*noise(vec2(uv.x*.8,.43)) + .033*abs(uv.x)
                     + .013*noise(vec2(uv.x*6.,.15));
      float rim = smoothstep(-.0009,.0009,mountains-h);
      float mist = noise(uv*vec2(.83,9.)) + .56*noise(uv*vec2(4.,38.));
      float air = .008 + haze*(.97+.19*mist);
      air += .34*exp(-h*53.);
      float hills = .23+haze*.32 + .22*noise(uv*vec2(4.,15.)) + .36*exp(-h*53.);
      return mix(mix(air,hills,rim),1.,light*(1.-smoothstep(.085,.27,h)));
    }

    float crust(vec2 p) {
      float n = noise(p/13.);
      vec2 st = p/5.5 + n*.061;
      float c = texture(salt,st).r;
      float chips = texture(salt,p*1.3).r;
      float dust = texture(shale,p*.26).r;
      float wind = noise(p*vec2(.08,.57));
      float wear = clamp(.43-1.6*n+.38*wind,.07,.87);
      float rough = mix(c,.84,wear)+.44*(chips-.74)+.33*(dust-.37);
      return clamp(rough+.24*wind+.17*n,0.,1.1);
    }

    float plain(float light) {
      float x = world.x, z = world.z;
      float c = crust(uv);
      float reach = smoothstep(.14,.53,t);
      // A long grazing shadow recedes as the leading edge rises.
      float penumbra = smoothstep(21.-reach*6.,26.+reach*4.,z+.2*x+2.*noise(uv*.047));
      float bounce = smoothstep(32.,65.,z);
      float shade = penumbra*(1.-bounce)*reach;
      float dist = 20.-z;
      float offset = abs(x - dist*.39);
      float blur = .021 + .012*abs(dist);
      float shadow = (1.-smoothstep(.29-blur,.29+blur,offset))
                   * smoothstep(-.28,-.02,dist)*(1.-smoothstep(12.,14.,dist));
      float fog = smoothstep(5.,46.,depth);
      c = mix(c,1.,fog*.78);
      c *= 1.-.91*shadow;
      c *= 1.-.84*exp(-2.7*length(vec2(x,dist)));
      c *= 1.-.11*exp(-depth*.22);
      float reflected = exp(-abs(x-3.)*.28) * (.105 + .9*bounce);
      float dark = (.08+reflected)*pow(c,2.1) + .08*bounce;
      return mix(c,dark,shade) + light*smoothstep(43.,70.,z)*.48;
    }

    float stone() {
      vec3 normal = normalize(cross(dFdx(world), dFdy(world)));
      vec3 sun = normalize(vec3(-.84,.37,-.35));
      float diffuse = max(0.,dot(normal,sun));
      if (part == 2) {
        return crust(uv) * (.88+.22*diffuse);
      }
      if (part == 3) {
        float stratum = uv.y + .048*noise(uv*vec2(.31,.14));
        vec2 p = vec2(uv.x,stratum*.98);
        float rock = texture(shale,p).r;
        float streak = texture(shale,p*vec2(2.6,4.2)).r;
        float frost = smoothstep(.934,1.,stratum + .07*streak);
        float bands = noise(vec2(p.x*.054,stratum*3.5));
        float seams = smoothstep(.015,.09,abs(bands-.06));
        float sunlit = noise(vec2(p.x*.4,uv.y*.05));
        float value = rock*.91 + streak*.24 + bands*.5 + frost*.5;
        return value * (.49 + .19*diffuse + sunlit*.6 + .17*seams) * (.32+.75*uv.y);
      }
      float rock = texture(shale,uv*vec2(.1,.16)).r;
      float shine = smoothstep(39.,63.,world.z);
      return rock * (.075+.09*diffuse + shine*shine*.9+.11*noise(uv*.12));
    }

    void main() {
      float light = smoothstep(.29,.475,t);
      float c;
      if (part == 0) c = sky(light);
      else if (part == 1) c = plain(light);
      else if (part <= 4) c = stone();
      else {
        c = (part == 5 ? .031 : .135) + .03*noise(uv*vec2(3.,.6));
        if (part == 5 && uv.x < .041) c += .44;
      }
      // The portal is brightest at the far end of the cavern.
      float glow = smoothstep(45.,70.,world.z) * light;
      if (part != 0) c += glow*glow*.62;
      c += grain(gl_FragCoord.xy)*.018;
      c = mix(clamp(c,0.,1.),1.,smoothstep(.805,.994,t));
      color = vec4(vec3(c),1.);
    }`;

  function createRenderer(gl, images) {
    const program = gl.createProgram();
    function attach(type, source) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    attach(gl.VERTEX_SHADER, vertex);
    attach(gl.FRAGMENT_SHADER, fragment);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error('Horizon shader');
    gl.useProgram(program);
    const uniform = key => gl.getUniformLocation(program, key);
    const part = uniform('part'), time = uniform('t'), eye = uniform('eye');
    const aspect = uniform('aspect'), portrait = uniform('portrait');
    const filter = gl.getExtension('EXT_texture_filter_anisotropic');
    images.forEach((image, i) => {
      gl.activeTexture(gl.TEXTURE0 + i);
      gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, gl.RED, gl.UNSIGNED_BYTE, image);
      gl.generateMipmap(gl.TEXTURE_2D);
      if (filter && i === 0) {
        const max = gl.getParameter(filter.MAX_TEXTURE_MAX_ANISOTROPY_EXT);
        gl.texParameterf(gl.TEXTURE_2D, filter.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(4, max));
      }
      gl.uniform1i(uniform(['salt','shale','relief'][i]), i);
    });

    function grid(cols, rows) {
      const points = [], indices = [];
      for (let y = 0; y <= rows; y++) {
        for (let x = 0; x <= cols; x++) {
          points.push(x/cols, y/rows);
          if (!x || !y) continue;
          const i = y*(cols+1)+x, j = i-cols-1;
          indices.push(j-1,j,i, i,i-1,j-1);
        }
      }
      const vao = gl.createVertexArray();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(points), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer());
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(indices), gl.STATIC_DRAW);
      return id => {
        gl.uniform1i(part, id);
        gl.bindVertexArray(vao);
        gl.drawElements(gl.TRIANGLES, indices.length, gl.UNSIGNED_SHORT, 0);
      };
    }

    const quad = grid(1,1), floor = grid(96,116);
    const fold = grid(360,80), face = grid(360,40);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    return (t, width, height) => {
      const ratio = width/height;
      const mobile = Math.max(0, Math.min(1, (1.1-ratio)*1.6));
      const scale = Math.min(devicePixelRatio, Math.sqrt((mobile ? 900000 : 1800000)/(width*height)), 2);
      const w = Math.round(width*scale), h = Math.round(height*scale);
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
        gl.viewport(0, 0, w, h);
      }
      const turn = Math.min(1, t*1.8);
      gl.uniform3f(eye, 3.0*turn*turn*(3-2*turn), 1.08+1.56*t, 17*t+49*t*t);
      gl.uniform1f(aspect, ratio);
      gl.uniform1f(portrait, mobile);
      gl.uniform1f(time, t);
      gl.clearColor(1,1,1,1);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      if (t < .56) { quad(5); quad(6); }
      floor(1);
      if (t > .01) {
        if (t < .57) { face(3); fold(2); }
        if (t > .26) fold(4);
      }
      if (t < .54) quad(0);
    };
  }

  let render;
  let started = false;
  let frame = 0;

  async function load() {
    started = true;
    const gl = canvas.getContext('webgl2', {
      alpha: false, antialias: false, failIfMajorPerformanceCaveat: true
    });
    if (!gl) return;
    const images = await Promise.all(['salt.jpg', 'shale.jpg', 'relief.webp'].map(async name => {
      const image = new Image();
      image.src = '/static/horizon/' + name;
      await image.decode();
      return image;
    }));
    render = createRenderer(gl, images);
    if (gl.isContextLost() || gl.getError() !== gl.NO_ERROR) throw Error('Horizon setup');
    schedule();
  }

  // Never insert multiple screens of scroll above an anchor or someone
  // already reading. A late enhancement can wait until they return to the top.
  function draw() {
    frame = 0;
    if (document.hidden || motion.matches) return;
    if (!shot.classList.contains('rolling')) {
      if (scrollY > 0) return;
      if (!started) load().catch(fallback);
      if (!render) return;
      shot.classList.add('rolling');
    }
    const {top, height, width, bottom} = shot.getBoundingClientRect();
    if (bottom <= 0 || !width) return;
    const view = canvas.clientHeight;
    const t = Math.min(1, Math.max(0, -top / Math.max(1, height-view)));
    shot.classList.toggle('cleared', t >= .994);
    if (t < .994) render(t, width, view);
  }

  function schedule() {
    if (!frame) frame = requestAnimationFrame(draw);
  }

  function collapse() {
    if (!shot.classList.contains('rolling')) return;
    const section = shot.nextElementSibling;
    const before = section.getBoundingClientRect().top;
    shot.classList.remove('rolling');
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

  canvas.addEventListener('webglcontextlost', fallback);
  motion.addEventListener('change', () => {
    if (motion.matches) collapse();
    else schedule();
  });
  addEventListener('scroll', schedule, {passive:true});
  addEventListener('resize', schedule);
  document.addEventListener('visibilitychange', schedule);
  schedule();
})();
