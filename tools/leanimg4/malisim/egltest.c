// egltest.c: GBM + EGL + GLES2 clear test against the real libmali (no headers: everything by dlopen).
// usage: egltest [W H]   prints STEP lines; reads back pixels with glReadPixels and prints the first pixel.
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <dlfcn.h>
#include <stdint.h>
typedef void *EGLDisplay, *EGLConfig, *EGLContext, *EGLSurface;
#define EGL_NONE 0x3038
#define EGL_SURFACE_TYPE 0x3033
#define EGL_WINDOW_BIT 4
#define EGL_PBUFFER_BIT 1
#define EGL_RENDERABLE_TYPE 0x3040
#define EGL_OPENGL_ES2_BIT 4
#define EGL_RED_SIZE 0x3024
#define EGL_GREEN_SIZE 0x3023
#define EGL_BLUE_SIZE 0x3022
#define EGL_ALPHA_SIZE 0x3021
#define EGL_CONTEXT_CLIENT_VERSION 0x3098
#define EGL_OPENGL_ES_API 0x30A0
#define EGL_WIDTH 0x3057
#define EGL_HEIGHT 0x3056
#define EGL_PLATFORM_GBM_KHR 0x31D7
#define EGL_VENDOR 0x3053
#define EGL_VERSION 0x3054
#define EGL_EXTENSIONS 0x3055
#define EGL_NATIVE_VISUAL_ID 0x302E
#define GL_COLOR_BUFFER_BIT 0x4000
#define GL_RGBA 0x1908
#define GL_UNSIGNED_BYTE 0x1401
#define GL_RENDERER 0x1F01
#define GL_VERSION 0x1F02
#define GBM_FORMAT_XRGB8888 0x34325258
#define GBM_BO_USE_RENDERING 4
#define GBM_BO_USE_SCANOUT 1
#define L(h,n) (n=(void*)dlsym(h,#n)); if(!n){printf("MISSING %s\n",#n);}
static void *(*gbm_create_device)(int); static void *(*gbm_surface_create)(void*,unsigned,unsigned,unsigned,unsigned);
static void *(*eglGetPlatformDisplay)(unsigned,void*,const void*); static void *(*eglGetDisplay)(void*);
static unsigned (*eglInitialize)(void*,int*,int*); static unsigned (*eglBindAPI)(unsigned);
static unsigned (*eglChooseConfig)(void*,const int*,void**,int,int*); static unsigned (*eglGetConfigAttrib)(void*,void*,int,int*);
static void *(*eglCreateContext)(void*,void*,void*,const int*); static void *(*eglCreateWindowSurface)(void*,void*,void*,const int*);
static void *(*eglCreatePbufferSurface)(void*,void*,const int*);
static unsigned (*eglMakeCurrent)(void*,void*,void*,void*); static unsigned (*eglSwapBuffers)(void*,void*);
static const char *(*eglQueryString)(void*,int); static int (*eglGetError)(void);
static void (*glClearColor)(float,float,float,float), (*glClear)(unsigned), (*glFinish)(void), (*glReadPixels)(int,int,int,int,unsigned,unsigned,void*);
static const unsigned char *(*glGetString)(unsigned);
static unsigned (*glCreateShader)(unsigned); static void (*glShaderSource)(unsigned,int,const char**,const int*), (*glCompileShader)(unsigned), (*glAttachShader)(unsigned,unsigned), (*glLinkProgram)(unsigned), (*glUseProgram)(unsigned), (*glBindAttribLocation)(unsigned,unsigned,const char*), (*glVertexAttribPointer)(unsigned,int,unsigned,unsigned char,int,const void*), (*glEnableVertexAttribArray)(unsigned), (*glDrawArrays)(unsigned,int,int), (*glViewport)(int,int,int,int);
static unsigned (*glCreateProgram)(void);
static void dumpppm(const char*n,int W,int H){ char fn[64]; snprintf(fn,64,"/tmp/%s.ppm",n); FILE*f=fopen(fn,"wb"); if(!f) return; unsigned char*b=malloc(W*H*4); glReadPixels(0,0,W,H,GL_RGBA,GL_UNSIGNED_BYTE,b); fprintf(f,"P6\n%d %d\n255\n",W,H); for(int y=H-1;y>=0;y--) for(int x=0;x<W;x++) fwrite(b+(y*W+x)*4,1,3,f); fclose(f); free(b); printf("STEP wrote %s\n",fn); }
int main(int argc,char**argv){
  int W=argc>1?atoi(argv[1]):64,H=argc>2?atoi(argv[2]):64; int usegbm=!getenv("NOGBM"); setvbuf(stdout,0,_IONBF,0);
  void *egl=dlopen("libEGL.so.1",RTLD_NOW|RTLD_GLOBAL); void *gl=dlopen("libGLESv2.so.2",RTLD_NOW|RTLD_GLOBAL); void *gbm=dlopen("libgbm.so.1",RTLD_NOW|RTLD_GLOBAL);
  printf("STEP dlopen egl=%p gles=%p gbm=%p %s\n",egl,gl,gbm,dlerror()?"(err)":""); if(!egl||!gl) return 2;
  L(egl,eglGetPlatformDisplay) L(egl,eglGetDisplay) L(egl,eglInitialize) L(egl,eglBindAPI) L(egl,eglChooseConfig) L(egl,eglGetConfigAttrib) L(egl,eglCreateContext) L(egl,eglCreateWindowSurface) L(egl,eglCreatePbufferSurface) L(egl,eglMakeCurrent) L(egl,eglSwapBuffers) L(egl,eglQueryString) L(egl,eglGetError)
  L(gl,glClearColor) L(gl,glClear) L(gl,glFinish) L(gl,glReadPixels) L(gl,glGetString) L(gl,glCreateShader) L(gl,glShaderSource) L(gl,glCompileShader) L(gl,glAttachShader) L(gl,glLinkProgram) L(gl,glUseProgram) L(gl,glBindAttribLocation) L(gl,glVertexAttribPointer) L(gl,glEnableVertexAttribArray) L(gl,glDrawArrays) L(gl,glViewport) L(gl,glCreateProgram)
  void *dev=0,*surf=0; int fd=-1;
  if(usegbm){ L(gbm,gbm_create_device) L(gbm,gbm_surface_create)
    fd=open(getenv("DRM")?getenv("DRM"):"/dev/dri/card0",O_RDWR); printf("STEP open drm fd=%d\n",fd);
    dev=gbm_create_device(fd); printf("STEP gbm_create_device %p\n",dev); if(!dev) return 3; }
  void *dpy= usegbm? eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR,dev,0) : eglGetDisplay(0);
  printf("STEP eglGetDisplay %p err=%x\n",dpy,eglGetError()); if(!dpy) return 4;
  int maj=0,min=0; unsigned ok=eglInitialize(dpy,&maj,&min); printf("STEP eglInitialize ok=%u %d.%d err=%x\n",ok,maj,min,eglGetError()); if(!ok) return 5;
  printf("STEP EGL vendor=%s version=%s\n",eglQueryString(dpy,EGL_VENDOR),eglQueryString(dpy,EGL_VERSION));
  eglBindAPI(EGL_OPENGL_ES_API);
  int ca[]={EGL_SURFACE_TYPE,usegbm?EGL_WINDOW_BIT:EGL_PBUFFER_BIT,EGL_RENDERABLE_TYPE,(getenv("UBO")||getenv("ES3"))?0x40:EGL_OPENGL_ES2_BIT,EGL_RED_SIZE,8,EGL_GREEN_SIZE,8,EGL_BLUE_SIZE,8,EGL_NONE};
  void *cfgs[64]; int n=0; ok=eglChooseConfig(dpy,ca,cfgs,64,&n); printf("STEP eglChooseConfig ok=%u n=%d\n",ok,n); if(!ok||!n) return 6;
  void *cfg=cfgs[0];
  if(usegbm){ for(int i=0;i<n;i++){int id=0;eglGetConfigAttrib(dpy,cfgs[i],EGL_NATIVE_VISUAL_ID,&id); if(id==GBM_FORMAT_XRGB8888){cfg=cfgs[i];break;}} }
  int cx[]={EGL_CONTEXT_CLIENT_VERSION,(getenv("UBO")||getenv("ES3"))?3:2,EGL_NONE}; void *ctx=eglCreateContext(dpy,cfg,0,cx); printf("STEP eglCreateContext %p err=%x\n",ctx,eglGetError()); if(!ctx) return 7;
  void *s;
  if(usegbm){ surf=gbm_surface_create(dev,W,H,GBM_FORMAT_XRGB8888,GBM_BO_USE_RENDERING|GBM_BO_USE_SCANOUT); printf("STEP gbm_surface_create %p\n",surf); s=eglCreateWindowSurface(dpy,cfg,surf,0);}
  else { int pa[]={EGL_WIDTH,W,EGL_HEIGHT,H,EGL_NONE}; s=eglCreatePbufferSurface(dpy,cfg,pa);} 
  printf("STEP eglCreateSurface %p err=%x\n",s,eglGetError()); if(!s) return 8;
  ok=eglMakeCurrent(dpy,s,s,ctx); printf("STEP eglMakeCurrent ok=%u err=%x\n",ok,eglGetError()); if(!ok) return 9;
  printf("STEP GL_VERSION=%s GL_RENDERER=%s\n",glGetString(GL_VERSION),glGetString(GL_RENDERER));
  glClearColor(0.25f,0.5f,0.75f,1.0f); glClear(GL_COLOR_BUFFER_BIT); glFinish();
  unsigned char px[16]={0}; glReadPixels(0,0,2,2,GL_RGBA,GL_UNSIGNED_BYTE,px);
  printf("STEP clear pixel0 = %d %d %d %d (want 64 128 191 255)\n",px[0],px[1],px[2],px[3]);
  if(getenv("DRAW")){ // flat red triangle covering the lower-left half; centre pixel (16,16) is inside, (60,4) is outside
    const char *vs="attribute vec2 p; void main(){ gl_Position=vec4(p,0.0,1.0); }", *fs="precision mediump float; void main(){ gl_FragColor=vec4(1.0,0.0,0.0,1.0); }";
    unsigned v=glCreateShader(0x8B31), f=glCreateShader(0x8B30), pr=glCreateProgram(); glShaderSource(v,1,&vs,0); glCompileShader(v); glShaderSource(f,1,&fs,0); glCompileShader(f);
    glAttachShader(pr,v); glAttachShader(pr,f); glBindAttribLocation(pr,0,"p"); glLinkProgram(pr); glUseProgram(pr);
    static const float tri[]={-1,-1, 1,-1, -1,1}; glViewport(0,0,W,H); glVertexAttribPointer(0,2,0x1406,0,0,tri); glEnableVertexAttribArray(0); glDrawArrays(4,0,3); glFinish();
    unsigned char a[4]={0},b[4]={0}; glReadPixels(16,16,1,1,GL_RGBA,GL_UNSIGNED_BYTE,a); glReadPixels(60,60,1,1,GL_RGBA,GL_UNSIGNED_BYTE,b);
    printf("STEP draw inside = %d %d %d %d (want 255 0 0 255), outside = %d %d %d %d (want 64 128 191 255)\n",a[0],a[1],a[2],a[3],b[0],b[1],b[2],b[3]); }

  if(getenv("UBO")){ // uniform block: gl_FragColor = v[2]*2 where v[2]=(0.25,0.125,0.0625,0.5): want 128 64 32 255 over the whole target (UBO_V=1: read in the vertex shader)
    #define G(n) void *n##_=dlsym(gl,#n)
    G(glGenBuffers); G(glBindBuffer); G(glBufferData); G(glBindBufferBase); G(glGetUniformBlockIndex); G(glUniformBlockBinding);
    void (*gen)(int,unsigned*)=glGenBuffers_; void (*bind)(unsigned,unsigned)=glBindBuffer_; void (*bdata)(unsigned,long,const void*,unsigned)=glBufferData_; void (*bbase)(unsigned,unsigned,unsigned)=glBindBufferBase_;
    unsigned (*gbi)(unsigned,const char*)=glGetUniformBlockIndex_; void (*ubb)(unsigned,unsigned,unsigned)=glUniformBlockBinding_;
    int vub=getenv("UBO_V")!=0;
    const char *vs=vub?"#version 300 es\nlayout(location=0) in vec2 p; layout(std140) uniform B { vec4 v[4]; } u; out vec4 col; void main(){ gl_Position=vec4(p,0.0,1.0); col=u.v[2]*2.0; }\n"
                      :"#version 300 es\nlayout(location=0) in vec2 p; void main(){ gl_Position=vec4(p,0.0,1.0); }\n";
    const char *fs=vub?"#version 300 es\nprecision highp float; in vec4 col; out vec4 o; void main(){ o=col; }\n"
                      :"#version 300 es\nprecision highp float; layout(std140) uniform B { vec4 v[4]; } u; out vec4 o; void main(){ o=u.v[2]*2.0; }\n";
    unsigned v=glCreateShader(0x8B31), f=glCreateShader(0x8B30), pr=glCreateProgram(); glShaderSource(v,1,&vs,0); glCompileShader(v); glShaderSource(f,1,&fs,0); glCompileShader(f);
    glAttachShader(pr,v); glAttachShader(pr,f); glLinkProgram(pr); glUseProgram(pr);
    float data[16]={0,0,0,0, 0,0,0,0, 0.25f,0.125f,0.0625f,0.5f, 0,0,0,0}; unsigned bo=0; gen(1,&bo); bind(0x8A11,bo); bdata(0x8A11,sizeof data,data,0x88E4); bbase(0x8A11,0,bo); ubb(pr,gbi(pr,"B"),0);
    static const float tri[]={-1,-1, 3,-1, -1,3}; glViewport(0,0,W,H); glVertexAttribPointer(0,2,0x1406,0,0,tri); glEnableVertexAttribArray(0); glDrawArrays(4,0,3); glFinish();
    unsigned char a[4]={0}; glReadPixels(W/2,H/2,1,1,GL_RGBA,GL_UNSIGNED_BYTE,a);
    printf("STEP ubo%s pixel = %d %d %d %d (want 128 64 32 255)\n",vub?"(vertex)":"(fragment)",a[0],a[1],a[2],a[3]); dumpppm("ubo",W,H); }
  if(getenv("BRANCH")){ // dynamic loop and if (needs ES3=1): n=int(x)/8 passes of acc+=0.125, then a branch on n: want x=4 -> 0 0 0 255, x=20 -> 64 0 0 255, x=44 -> 159 255 0 255
    const char *vs="#version 300 es\nlayout(location=0) in vec2 p; void main(){ gl_Position=vec4(p,0.0,1.0); }\n",
      *fs="#version 300 es\nprecision highp float; out vec4 o; void main(){ int n=int(gl_FragCoord.x)/8; float acc=0.0; for(int i=0;i<n;i++){ acc+=0.125; } float g=0.0; if(n>3){ g=1.0; } o=vec4(acc,g,0.0,1.0); }\n";
    unsigned v=glCreateShader(0x8B31), f=glCreateShader(0x8B30), pr=glCreateProgram(); glShaderSource(v,1,&vs,0); glCompileShader(v); glShaderSource(f,1,&fs,0); glCompileShader(f);
    glAttachShader(pr,v); glAttachShader(pr,f); glLinkProgram(pr); glUseProgram(pr);
    static const float tri[]={-1,-1, 3,-1, -1,3}; glViewport(0,0,W,H); glVertexAttribPointer(0,2,0x1406,0,0,tri); glEnableVertexAttribArray(0); glDrawArrays(4,0,3); glFinish();
    unsigned char a[4]={0},b[4]={0},c[4]={0}; glReadPixels(4,8,1,1,GL_RGBA,GL_UNSIGNED_BYTE,a); glReadPixels(20,8,1,1,GL_RGBA,GL_UNSIGNED_BYTE,b); glReadPixels(44,8,1,1,GL_RGBA,GL_UNSIGNED_BYTE,c);
    printf("STEP branch x4 = %d %d %d %d (want 0 0 0 255), x20 = %d %d %d %d (want 64 0 0 255), x44 = %d %d %d %d (want 159 255 0 255)\n",a[0],a[1],a[2],a[3],b[0],b[1],b[2],b[3],c[0],c[1],c[2],c[3]); dumpppm("branch",W,H); }
  if(getenv("FBO2")){ // BO2 shtest control: ES 3.1 shader, clear 0,0,0,0, VBO vec4 position, full-screen triangle into an RGBA8 renderbuffer FBO: want 255 0 0 255 everywhere
    void (*gfb)(int,unsigned*)=dlsym(gl,"glGenFramebuffers"), (*bfb)(unsigned,unsigned)=dlsym(gl,"glBindFramebuffer"), (*grb)(int,unsigned*)=dlsym(gl,"glGenRenderbuffers"), (*brb)(unsigned,unsigned)=dlsym(gl,"glBindRenderbuffer"),
      (*rbs)(unsigned,unsigned,int,int)=dlsym(gl,"glRenderbufferStorage"), (*fbr)(unsigned,unsigned,unsigned,unsigned)=dlsym(gl,"glFramebufferRenderbuffer");
    unsigned fb=0,rb=0; gfb(1,&fb); bfb(0x8D40,fb); grb(1,&rb); brb(0x8D41,rb); rbs(0x8D41,0x8058,W,H); fbr(0x8D40,0x8CE0,0x8D41,rb);
    const char *vs="#version 310 es\nlayout(location=0) in vec4 p;\nvoid main(){ gl_Position=p; }\n", *fs="#version 310 es\nprecision highp float;\nlayout(location=0) out vec4 o;\nvoid main(){ o=vec4(1.0,0.0,0.0,1.0); }\n";
    unsigned v=glCreateShader(0x8B31), f=glCreateShader(0x8B30), pr=glCreateProgram(); glShaderSource(v,1,&vs,0); glCompileShader(v); glShaderSource(f,1,&fs,0); glCompileShader(f);
    glAttachShader(pr,v); glAttachShader(pr,f); glLinkProgram(pr); glUseProgram(pr); bfb(0x8D40,fb); glViewport(0,0,W,H); glClearColor(0,0,0,0); glClear(GL_COLOR_BUFFER_BIT);
    static const float tri[]={-1,-1,0.5f,1, 3,-1,0.5f,1, -1,3,0.5f,1}; unsigned bo=0; void (*gen)(int,unsigned*)=dlsym(gl,"glGenBuffers"); void (*bind)(unsigned,unsigned)=dlsym(gl,"glBindBuffer"); void (*bdata)(unsigned,long,const void*,unsigned)=dlsym(gl,"glBufferData"); gen(1,&bo); bind(0x8892,bo); bdata(0x8892,sizeof tri,tri,0x88E4);
    glVertexAttribPointer(0,4,0x1406,0,16,0); glEnableVertexAttribArray(0); glDrawArrays(4,0,3); glFinish();
    static unsigned char all[64*64*4]; glReadPixels(0,0,W,H,GL_RGBA,GL_UNSIGNED_BYTE,all); int nz=0; for(int i=0;i<W*H;i++) if(all[4*i]||all[4*i+3]) nz++;
    printf("STEP fbo2 nonzero=%d/%d px0 = %d %d %d %d (want 4096/4096, 255 0 0 255)\n",nz,W*H,all[0],all[1],all[2],all[3]); dumpppm("fbo2",W,H); }
  if(getenv("FBO")){ // draw into an FBO with a renderbuffer, then read back: want 255 128 0 255
    void (*gfb)(int,unsigned*)=dlsym(gl,"glGenFramebuffers"), (*bfb)(unsigned,unsigned)=dlsym(gl,"glBindFramebuffer"), (*grb)(int,unsigned*)=dlsym(gl,"glGenRenderbuffers"), (*brb)(unsigned,unsigned)=dlsym(gl,"glBindRenderbuffer"),
      (*rbs)(unsigned,unsigned,int,int)=dlsym(gl,"glRenderbufferStorage"), (*fbr)(unsigned,unsigned,unsigned,unsigned)=dlsym(gl,"glFramebufferRenderbuffer");
    unsigned (*cfs)(unsigned)=dlsym(gl,"glCheckFramebufferStatus"); unsigned fb=0,rb=0; gfb(1,&fb); grb(1,&rb); brb(0x8D41,rb); rbs(0x8D41,0x8058,W,H); bfb(0x8D40,fb); fbr(0x8D40,0x8CE0,0x8D41,rb);
    printf("STEP fbo status=%x (want 8cd5)\n",cfs(0x8D40));
    glClearColor(0,0,1,1); glClear(GL_COLOR_BUFFER_BIT);
    const char *vs="attribute vec2 p; void main(){ gl_Position=vec4(p,0.0,1.0); }", *fs="precision mediump float; void main(){ gl_FragColor=vec4(1.0,0.5,0.0,1.0); }";
    unsigned v=glCreateShader(0x8B31), f=glCreateShader(0x8B30), pr=glCreateProgram(); glShaderSource(v,1,&vs,0); glCompileShader(v); glShaderSource(f,1,&fs,0); glCompileShader(f);
    glAttachShader(pr,v); glAttachShader(pr,f); glBindAttribLocation(pr,0,"p"); glLinkProgram(pr); glUseProgram(pr);
    static const float tri[]={-1,-1, 1,-1, -1,1}; glViewport(0,0,W,H); glVertexAttribPointer(0,2,0x1406,0,0,tri); glEnableVertexAttribArray(0); glDrawArrays(4,0,3); glFinish();
    unsigned char a[4]={0},b[4]={0}; glReadPixels(16,16,1,1,GL_RGBA,GL_UNSIGNED_BYTE,a); glReadPixels(60,60,1,1,GL_RGBA,GL_UNSIGNED_BYTE,b);
    printf("STEP fbo inside = %d %d %d %d (want 255 128 0 255), outside = %d %d %d %d (want 0 0 255 255)\n",a[0],a[1],a[2],a[3],b[0],b[1],b[2],b[3]); dumpppm("fbo",W,H); }
  if(usegbm){ ok=eglSwapBuffers(dpy,s); printf("STEP eglSwapBuffers ok=%u err=%x\n",ok,eglGetError()); }
  printf("STEP DONE\n"); return 0; }
