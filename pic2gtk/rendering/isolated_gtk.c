/* A tiny private GTK 3 native image-surface renderer. No custom rasterizer.
 * No GTK headers required: declarations are the public C ABI already used
 * by gtk_renderer.py. The process receives one geometry family only.
 */
#define _POSIX_C_SOURCE 200809L
#include <time.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/types.h>
typedef void *P;
typedef struct { unsigned domain; int code; char *message; } Error;
extern int gtk_init_check(int *, char ***);
extern unsigned gtk_get_major_version(void),gtk_get_minor_version(void),gtk_get_micro_version(void);
extern P gtk_button_new(void),gtk_widget_get_style_context(P),gtk_css_provider_new(void),gtk_settings_get_default(void);
extern void gtk_style_context_add_class(P,const char *),gtk_style_context_add_provider(P,P,unsigned),gtk_style_context_remove_provider(P,P);
extern int gtk_css_provider_load_from_data(P,const char *,long,P);
extern int gtk_events_pending(void),gtk_main_iteration_do(int);
extern void gtk_render_background(P,P,double,double,double,double),gtk_render_frame(P,P,double,double,double,double);
extern P g_object_ref_sink(P);
extern void g_object_unref(P),g_object_set(P,const char *,...),g_object_get(P,const char *,...),g_free(P);
extern unsigned long g_signal_connect_data(P,const char *,void (*)(P,P,Error *,P),P,P,unsigned);
extern P cairo_image_surface_create(int,int,int),cairo_create(P);
extern void cairo_destroy(P),cairo_surface_destroy(P),cairo_surface_flush(P);
extern unsigned char *cairo_image_surface_get_data(P);
extern int cairo_image_surface_get_stride(P),cairo_surface_status(P),cairo_status(P);
extern const char *cairo_version_string(void);
static char parse_error[512];
static void parse(P provider,P section,Error *e,P user) {
    (void)provider;(void)section;(void)user;
    if(e && e->code!=4 && !parse_error[0]) snprintf(parse_error,sizeof parse_error,"%s",e->message?e->message:"CSS parser");
}
static int response(unsigned char status,const void *data,uint32_t len) {
    unsigned char n[4]={len,len>>8,len>>16,len>>24};
    return fwrite(&status,1,1,stdout)==1 && fwrite(n,1,4,stdout)==4 && fwrite(data,1,len,stdout)==len && fflush(stdout)==0;
}
static uint32_t u32(const unsigned char *b) {
    return (uint32_t)b[0]|((uint32_t)b[1]<<8)|((uint32_t)b[2]<<16)|((uint32_t)b[3]<<24);
}
static int startup_error(int code,const char *phase) {
    fprintf(stderr,"PIC2GTK_GTK_INIT pid=%ld phase=%s exit=%d\n",(long)getpid(),phase,code);
    return code;
}
static double mono(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)!=0)return -1;
    return (double)t.tv_sec+(double)t.tv_nsec/1000000000.0;
}
int main(int argc,char **argv) {
    /* Fail when the owning worker vanishes, even if its pipe is inherited. */
    if(argc!=2 || prctl(PR_SET_PDEATHSIG,SIGTERM)!=0 || getppid()!=(pid_t)strtol(argv[1],NULL,10)) return startup_error(3,"owner");
    if(!gtk_init_check(NULL,NULL))return startup_error(20,"gtk_init_check");
    if(gtk_get_major_version()!=3 || gtk_get_minor_version()!=24)return startup_error(21,"gtk_version");
    P widget=gtk_button_new(); if(!widget)return startup_error(22,"widget");
    g_object_ref_sink(widget); P ctx=gtk_widget_get_style_context(widget);
    if(!ctx || !gtk_settings_get_default())return startup_error(23,"context_settings");
    gtk_style_context_add_class(ctx,"pic2gtk");
    g_object_set(gtk_settings_get_default(),"gtk-enable-animations",0,NULL);
    g_object_set(gtk_settings_get_default(),"gtk-theme-name","Adwaita",NULL);
    /* Accept the first empty queue. A second poll can observe a new event. */
    double start=mono();
    if(start<0)return startup_error(26,"clock");
    while(gtk_events_pending()){
        double now=mono();
        if(now<0)return startup_error(26,"clock");
        if(now-start>=2.0)return startup_error(24,"event_drain");
        gtk_main_iteration_do(0);
    }
    char *theme=NULL;g_object_get(gtk_settings_get_default(),"gtk-theme-name",&theme,NULL);
    if(!theme || strcmp(theme,"Adwaita"))return startup_error(25,"theme");
    g_free(theme);
    char runtime[128];snprintf(runtime,sizeof runtime,"%u.%u.%u|%s",gtk_get_major_version(),gtk_get_minor_version(),gtk_get_micro_version(),cairo_version_string());
    if(!response(0,runtime,(uint32_t)strlen(runtime)))return startup_error(5,"hello_write");
    P previous=NULL;
    unsigned char header[12];
    unsigned char *out=NULL;
    size_t capacity=0;
    while(fread(header,1,12,stdin)==12) {
        uint32_t len=u32(header),w=u32(header+4),h=u32(header+8);
        if(!len || len>150000 || !w || w>512 || !h || h>512)return 6;
        char *css=malloc(len+1);if(!css)return 7;
        if(fread(css,1,len,stdin)!=len){free(css);return 6;}css[len]=0;
        double t0=mono();
        P provider=gtk_css_provider_new();if(!provider){free(css);return 7;}
        parse_error[0]=0;g_signal_connect_data(provider,"parsing-error",parse,NULL,NULL,0);
        int ok=gtk_css_provider_load_from_data(provider,css,len,NULL);free(css);
        if(!ok || parse_error[0]){
            g_object_unref(provider);
            if(!parse_error[0])strcpy(parse_error,"GTK CSS parse failed");
            if(!response(1,parse_error,strlen(parse_error)))return 5;
            continue;
        }
        if(previous){gtk_style_context_remove_provider(ctx,previous);g_object_unref(previous);}
        gtk_style_context_add_provider(ctx,provider,800);previous=provider;
        double t1=mono();
        P surface=cairo_image_surface_create(0,w,h);
        if(!surface || cairo_surface_status(surface))return 7;
        P cr=cairo_create(surface);if(!cr || cairo_status(cr))return 7;
        gtk_render_background(ctx,cr,0,0,w,h);gtk_render_frame(ctx,cr,0,0,w,h);
        cairo_surface_flush(surface);
        int stride=cairo_image_surface_get_stride(surface);unsigned char *src=cairo_image_surface_get_data(surface);
        if(!src || stride<(int)(w*4) || cairo_status(cr) || cairo_surface_status(surface))return 7;
        double t2=mono();
        uint32_t size=w*h*4;
        if(capacity<size+24u){
            unsigned char *next=realloc(out,size+24u);
            if(!next)return 7;
            out=next;capacity=size+24u;
        }
        for(uint32_t y=0;y<h;y++)for(uint32_t x=0;x<w;x++){
            unsigned char *a=src+y*stride+x*4,*b=out+(y*w+x)*4;
#if __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
            b[0]=a[2];b[1]=a[1];b[2]=a[0];b[3]=a[3];
#else
            b[0]=a[1];b[1]=a[2];b[2]=a[3];b[3]=a[0];
#endif
        }
        double t3=mono();
        double intervals[]={t1-t0,t2-t1,t3-t2};
        for(int i=0;i<3;i++){
            uint64_t ns=intervals[i]>=0 && intervals[i]<15 ? (uint64_t)(intervals[i]*1e9) : 0;
            for(int j=0;j<8;j++)out[size+i*8+j]=(unsigned char)(ns>>(8*j));
        }
        int sent=response(0,out,size+24u);cairo_destroy(cr);cairo_surface_destroy(surface);
        if(!sent)return 5;
    }
    if(previous){gtk_style_context_remove_provider(ctx,previous);g_object_unref(previous);}
    free(out);g_object_unref(widget);return 0;
}
