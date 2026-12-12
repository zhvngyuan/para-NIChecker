#include <pthread.h>
#include <assert.h>



int x;
int y;
int n;

void ISR_L();
void ISR_H();

void *ISR_L(void *arg){
  
  x=2;
  n=1;
  assert(x==2);
  assert(n==1);
  return NULL;
}

void *ISR_H(void *arg){
  y=1;
  n=2;
  assert(y==1);
  assert(n==2);

}

void *main_task(void *arg){

 while(1){
  
   x=1;
   y=2;  
   assert(y==2);
   assert(x==1);
  }
  

  
  return 0;
}

int main(){
  pthread_t t0, t1, t2, t3, t4, t5, t6;
  pthread_create(&t0, 0, main_task, 0);
  pthread_create(&t1, 0, ISR_L, 0);
  pthread_create(&t2, 0, ISR_L, 0);
  pthread_create(&t3, 0, ISR_L, 0);
  pthread_create(&t4, 0, ISR_H, 0);
  pthread_create(&t5, 0, ISR_H, 0);
  pthread_create(&t6, 0, ISR_H, 0);
}
