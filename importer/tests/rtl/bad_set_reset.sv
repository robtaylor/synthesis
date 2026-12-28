// both an asynchronous set and reset
module bad_set_reset (input logic clk, s, r, d, output logic q);
    always_ff @(posedge clk or posedge s or posedge r)
        if (r) q <= 0;
        else if (s) q <= 1;
        else q <= d;
endmodule
