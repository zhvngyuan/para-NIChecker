


int x;
int y;
int n;

void ISR_L();
void ISR_H();

void ISR_L(){
  
  x=2;
  n=1;
  assert(x==2);
  assert(n==1);
  return NULL;
}

void ISR_H(){
  y=1;
  n=2;
  assert(y==1);
  assert(n==2);

}

int main(void){

 while(1){
  
   x=1;
   y=2;  
   assert(y==2);
   assert(x==1);
  }
  

  
  return 0;
}
