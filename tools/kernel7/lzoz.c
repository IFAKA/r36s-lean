/* lzoz: lzop-format writer/reader that the Linux kernel unlzo accepts (initramfs LZO).
   build: cc -O2 -I/opt/homebrew/include lzoz.c -L/opt/homebrew/lib -llzo2 -o lzoz
   use:   lzoz c IN OUT   |   lzoz d IN OUT  (d follows the kernel's parse_header and block loop) */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <lzo/lzo1x.h>
#define BLK (256*1024)
static void be32(uint8_t *p, uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
static uint32_t rd32(const uint8_t *p){return (uint32_t)p[0]<<24|p[1]<<16|p[2]<<8|p[3];}
static uint32_t adler(const uint8_t *b, size_t n){uint32_t a=1,s=0;while(n--){a=(a+*b++)%65521;s=(s+a)%65521;}return s<<16|a;}
static uint8_t *slurp(const char *f, size_t *n){FILE *fp=fopen(f,"rb");if(!fp){perror(f);exit(1);}fseek(fp,0,SEEK_END);*n=ftell(fp);fseek(fp,0,SEEK_SET);uint8_t *b=malloc(*n+1);if(fread(b,1,*n,fp)!=*n){perror("read");exit(1);}fclose(fp);return b;}
int main(int argc,char **argv){
  if(argc!=4||lzo_init()!=LZO_E_OK){fprintf(stderr,"usage: lzoz c|d IN OUT\n");return 2;}
  size_t n; uint8_t *in=slurp(argv[2],&n); FILE *o=fopen(argv[3],"wb");
  if(argv[1][0]=='c'){
    static const uint8_t magic[9]={0x89,'L','Z','O',0,0x0d,0x0a,0x1a,0x0a};
    uint8_t h[64]; int k=0;
    fwrite(magic,1,9,o);
    h[k++]=0x10;h[k++]=0x30; h[k++]=0x20;h[k++]=0x80; h[k++]=0x09;h[k++]=0x40; h[k++]=1; h[k++]=9;
    be32(h+k,0x03000001);k+=4; be32(h+k,0x81a4);k+=4; be32(h+k,0);k+=4; be32(h+k,0);k+=4; h[k++]=0;
    uint8_t c[4]; be32(c,adler(h,k)); fwrite(h,1,k,o); fwrite(c,1,4,o);
    uint8_t *wrk=malloc(LZO1X_999_MEM_COMPRESS), *out=malloc(BLK+BLK/16+64+3);
    for(size_t p=0;p<n;p+=BLK){
      size_t l=n-p<BLK?n-p:BLK; lzo_uint ol=0;
      if(lzo1x_999_compress(in+p,l,out,&ol,wrk)!=LZO_E_OK){fprintf(stderr,"compress failed\n");return 1;}
      uint8_t hd[12]; be32(hd,l); be32(hd+4,ol<l?ol:l); be32(hd+8,adler(in+p,l)); fwrite(hd,1,12,o);
      if(ol<l)fwrite(out,1,ol,o); else fwrite(in+p,1,l,o);
    }
    uint8_t z[4]={0,0,0,0}; fwrite(z,1,4,o);
  } else {
    /* kernel parse_header */
    const uint8_t *q=in; static const uint8_t magic[9]={0x89,'L','Z','O',0,0x0d,0x0a,0x1a,0x0a};
    if(memcmp(q,magic,9)){fprintf(stderr,"bad magic\n");return 1;} q+=9;
    unsigned ver=q[0]<<8|q[1]; q+=7; if(ver>=0x0940)q++;
    if(rd32(q)&0x800)q+=8; else q+=4;
    q+=8; if(ver>=0x0940)q+=4; q+=*q+1+4;
    uint8_t *out=malloc(BLK);
    for(;;){
      uint32_t dl=rd32(q); q+=4; if(!dl)break;
      uint32_t sl=rd32(q); q+=8;
      if(sl==0||sl>dl||dl>BLK){fprintf(stderr,"bad block\n");return 1;}
      lzo_uint t=dl;
      if(sl==dl)memcpy(out,q,dl); else if(lzo1x_decompress_safe(q,sl,out,&t,NULL)!=LZO_E_OK||t!=dl){fprintf(stderr,"decompress failed\n");return 1;}
      fwrite(out,1,dl,o); q+=sl;
    }
  }
  fclose(o); return 0;
}
