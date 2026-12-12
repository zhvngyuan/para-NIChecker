//#include<stdio.h>
//#include <assert.h>


int a[5];

int main() {
  
  int cnt = 10;  

  int output= 1;
  
  __asm__ volatile ("movl %1,%0" :"=r" (output) : "r" (cnt));
 
  assert(output == 10);
  
  
  return 0;
}


