_Bool __cs_loop_check = 1;
unsigned int __cs_active_thread[THREADS+1]={1};
unsigned int __cs_pc[THREADS+1];
unsigned int __cs_pc_cs[THREADS+1];
unsigned int __cs_thread_index;
unsigned int __cs_last_thread;
unsigned int __cs_thread_lines[] = {<insert-threadsizes-here>};


void *__cs_threadargs[THREADS+1];
typedef int cspthread_key_t;
cspthread_key_t __cs_keys[1][THREADS+2];
void (*__cs_key_destructor[1])(void*);

void pthread_exit(void *__cs_value_ptr) {
	if (__cs_key_destructor[0]!=0 && __cs_keys[0][__cs_thread_index+1]!=0) {
		__cs_key_destructor[0]((void *)__cs_keys[0][__cs_thread_index+1]);
	}
}