"""GPU post-processing. Each render thread owns its own offscreen GL context."""

import threading

import moderngl as gl
import skia

from .scene import SCENE

VERTEX = """
#version 330
out vec2 uv;
void main() {
    uv = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    gl_Position = vec4(uv*2.-1., 0., 1.);
}
"""

HEADER = """
#version 330
in vec2 uv;
out vec4 outColor;
uniform sampler2D source;
uniform sampler2D lower;
"""

DOWNSAMPLE = """
uniform bool prefilter;
uniform float threshold;
uniform float knee;
void main() {
    vec2 d = 1.0 / vec2(textureSize(source, 0));
    vec3 c = 4.0 * texture(source, uv).rgb;
    c += texture(source, uv+d).rgb + texture(source, uv-d).rgb;
    d.y = -d.y;
    c += texture(source, uv+d).rgb + texture(source, uv-d).rgb;
    c *= 0.125;
    if (prefilter) {
        float peak = max(c.r, max(c.g, c.b));
        float above = peak-threshold;
        float soft = clamp(above+knee, 0., 2.*knee);
        c *= max(above, soft*soft/(4.*knee+0.0001))/max(peak, 0.0001);
    }
    outColor = vec4(c, 1.);
}
"""

UPSAMPLE = """
void main() {
    vec2 d = 1. / vec2(textureSize(lower, 0));
    vec3 c = texture(lower, uv+vec2(d.x,0.)).rgb + texture(lower, uv-vec2(d.x,0.)).rgb;
    c += texture(lower, uv+vec2(0.,d.y)).rgb + texture(lower, uv-vec2(0.,d.y)).rgb;
    d *= .5;
    c += 2.*(texture(lower, uv+d).rgb + texture(lower, uv-d).rgb);
    d.y = -d.y;
    c += 2.*(texture(lower, uv+d).rgb + texture(lower, uv-d).rgb);
    outColor = vec4(mix(texture(source,uv).rgb, c/12., .7), 1.);
}
"""

FINAL = """
uniform float intensity;
uniform vec3 grade;
uniform bool aces;
vec3 film(vec3 c) {
    vec3 v = mat3(.59719,.076,.0284, .35458,.90834,.13383, .04823,.01566,.83777)*c;
    v = (v*(v+.0245786)-.000090537)/(v*(.983729*v+.432951)+.238081);
    return mat3(1.60475,-.10208,-.00327, -.53108,1.10813,-.07276, -.07367,-.00605,1.07602)*v;
}
void main() {
    vec3 c = texture(source, uv).rgb + intensity*texture(lower, uv).rgb;
    if (aces) c = film(clamp(c,0.,60.));
    c = clamp(c,0.,1.);
    float lum = dot(c, vec3(.2125,.7154,.0721));
    c = mix(vec3(lum), c*grade.x, grade.y);
    c = clamp((c-.5)*grade.z+.5, 0., 1.);
    c = mix(12.92*c,1.055*pow(c,vec3(1./2.4))-.055,step(vec3(.0031308),c));
    outColor = vec4(c.bgr, 1.);
}
"""

_local = threading.local()


class PostFX:
    def __init__(self, width, height):
        cfg = SCENE["post"]
        # Keep GL objects on their owning context when the preview changes size.
        if not hasattr(_local, "context"):
            _local.context = gl.create_standalone_context()
            _local.context.gc_mode = "auto"
        self.ctx = _local.context
        self.size = (width, height)
        self.source = self.texture(self.size)
        self.down = self.program(DOWNSAMPLE)
        self.up = self.program(UPSAMPLE)
        self.final = self.program(FINAL)
        self.down.program["threshold"] = cfg["threshold"]
        self.down.program["knee"] = cfg["threshold"] * cfg["knee"]
        self.final.program["intensity"] = cfg["intensity"]
        self.final.program["aces"] = cfg["aces"]
        self.chain = []
        # Prefilter at half resolution, then run the configured downsample passes.
        levels = cfg["levels"] + 1
        for _ in range(levels):
            width, height = width // 2, height // 2
            if min(width, height) < cfg["limit"]:
                break
            self.chain.append(self.ctx.framebuffer([self.texture((width, height))]))
        self.rebuild = [self.ctx.framebuffer([self.texture(f.size)]) for f in self.chain[:-1]]
        self.output = self.ctx.framebuffer([self.ctx.texture(self.size, 4)])

    def texture(self, size):
        texture = self.ctx.texture(size, 4, dtype="f2")
        texture.repeat_x = texture.repeat_y = False
        return texture

    def program(self, body):
        shader = self.ctx.program(vertex_shader=VERTEX, fragment_shader=HEADER + body)
        shader["source"] = 0
        if "lower" in shader:
            shader["lower"] = 1
        return self.ctx.vertex_array(shader, [])

    def gpu_surface(self):
        """Draw straight into the RGBA16F texture sampled by the bloom passes."""
        self.ganesh = skia.GrDirectContext.MakeGL()
        if self.ganesh is None:
            raise RuntimeError("无法创建 Skia GPU 上下文")
        # GL_TEXTURE_2D and GL_RGBA16F, owned by ModernGL.
        texture = skia.GrGLTextureInfo(0x0DE1, self.source.glo, 0x881A)
        self.backend = skia.GrBackendTexture(*self.size, skia.GrMipmapped.kNo, texture)
        surface = skia.Surface.MakeFromBackendTexture(
            self.ganesh,
            self.backend,
            skia.kTopLeft_GrSurfaceOrigin,
            4,
            skia.ColorType.kRGBA_F16_ColorType,
            None,
        )
        if surface is None:
            self.release_gpu()
            raise RuntimeError("显卡不支持 HDR 多重采样")
        return surface

    def release_gpu(self):
        # The worker's native GL context must still be current during teardown.
        self.ganesh.releaseResourcesAndAbandonContext()

    def process(self, source, grade, dest):
        if isinstance(source, skia.Surface):
            source.flushAndSubmit()
            self.ganesh.resetGLTextureBindings()
            self.ctx.enable_only(0)
            self.ganesh.resetContext()
        else:
            self.source.write(source)
        last = self.source
        for i, fb in enumerate(self.chain):
            last.use(0)
            self.down.program["prefilter"] = i == 0
            fb.use()
            self.down.render(vertices=3)
            last = fb.color_attachments[0]
        for i in reversed(range(len(self.rebuild))):
            self.chain[i].color_attachments[0].use(0)
            last.use(1)
            self.rebuild[i].use()
            self.up.render(vertices=3)
            last = self.rebuild[i].color_attachments[0]
        self.source.use(0)
        last.use(1)
        self.final.program["grade"] = grade
        self.output.use()
        self.final.render(vertices=3)
        self.output.read_into(dest, components=4)


def pipeline(width, height):
    fx = getattr(_local, "pipeline", None)
    if fx is None or fx.size != (width, height):
        _local.pipeline = PostFX(width, height)
    return _local.pipeline
