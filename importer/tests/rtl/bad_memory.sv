// can't be a memory because of how it's used
module bad_memory (input logic clk, rst_n, we, input logic [9:0] a, input logic [7:0] d, output logic [7:0] q);
    logic [7:0] m[1024];
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) for (int i = 0; i < 1024; i++) m[i] <= '0;
        else if (we) m[a] <= d;
    assign q = m[a];
endmodule
